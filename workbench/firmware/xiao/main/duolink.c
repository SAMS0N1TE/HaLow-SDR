#include "duolink.h"
#include "esp_timer.h"
#include "esp_system.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "mmwlan.h"
#include "mmdrv.h"
#include "sdkconfig.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Only application data inside the authenticated, single-peer test network. */
#define CHUNK 128
typedef struct {
    uint32_t seq;
    uint8_t size, data[CHUNK];
    int64_t callback_us;
    uint32_t driver_ms;
    int rssi, noise, frequency_units, bandwidth, tid, vif;
    bool radio_fields;
} delivery;
static QueueHandle_t inbox;
static bool active;
static uint8_t own[6], peer[6];
static int64_t last_command;
static volatile int state_event, scan_hits, scan_rssi, ap_peer_state;
static void medium(bool enabled){
    uint8_t cmd[]={0,0,0x1c,0x81,1,0,0,0,0xff,0xff,0,0,enabled}, answer[64];
    uint32_t n=sizeof answer;
    mmwlan_ate_execute_command(cmd,sizeof cmd,answer,&n);
}
#ifdef CONFIG_HALOW_AP_MODE
#define ROLE MMWLAN_VIF_AP
#define BENCH_AP_MAX_DBM 6
static void ap_status(const struct mmwlan_ap_sta_status *s,void *arg){
    (void)arg;ap_peer_state=s->state;
}
#else
#define ROLE MMWLAN_VIF_STA
static void scanned(const struct mmwlan_scan_result *s,void *arg){
    (void)arg;
    if(s->bssid && !memcmp(peer,s->bssid,6)){scan_hits++;scan_rssi=s->rssi;}
}
static void event_cb(const struct mmwlan_sta_event_cb_args *event,void *arg){
    (void)arg;state_event=event->event;
}
#endif
static int nibble(char c) {
    if (c >= '0' && c <= '9')
        return c - '0';
    if (c >= 'a' && c <= 'f')
        return c - 'a' + 10;
    return -1;
}
static bool decode(const char *s, uint8_t *out, unsigned n) {
    if (strlen(s) != n * 2)
        return false;
    for (unsigned i = 0; i < n; i++) {
        int a = nibble(s[i * 2]), b = nibble(s[i * 2 + 1]);
        if (a < 0 || b < 0)
            return false;
        out[i] = (a << 4) | b;
    }
    return true;
}
static void queue_delivery(const uint8_t *hdr, unsigned hn, const uint8_t *p, unsigned n,
                           const struct mmwlan_rx_metadata *info,
                           const struct mmdrv_rx_metadata *radio, int64_t callback_us) {
    if (hn < 14 || hdr[12] != 0x88 || hdr[13] != 0xb5 || memcmp(hdr, own, 6) ||
        memcmp(hdr + 6, peer, 6) || n < 9 || memcmp(p, "DUO2", 4))
        return;
    delivery m = {0};
    m.size = p[8];
    if (!m.size || m.size > CHUNK || n < 9 + m.size)
        return;
    memcpy(&m.seq, p + 4, 4);
    memcpy(m.data, p + 9, m.size);
    m.callback_us = callback_us;
    m.tid = info->tid;
    m.vif = info->vif;
    if (radio) {
        m.radio_fields = true;
        m.driver_ms = radio->read_timestamp_ms;
        m.rssi = radio->rssi;
        m.noise = radio->noise_dbm;
        m.frequency_units = radio->freq_100khz;
        m.bandwidth = radio->bw_mhz;
    }
    xQueueSend(inbox, &m, 0);
}
static void receive(struct mmpkt *pkt, const struct mmwlan_rx_metadata *info, void *arg) {
    (void)arg;
    int64_t now = esp_timer_get_time();
    unsigned len = mmpkt_peek_data_length(pkt);
    const struct mmdrv_rx_metadata *radio = mmpkt_get_metadata(pkt).rx;
    struct mmpktview *view = mmpkt_open(pkt);
    const uint8_t *data = mmpkt_get_data_start(view);
    if (len >= 14 && info && info->vif == ROLE) {
        queue_delivery(data, 14, data + 14, len - 14, info, radio, now);
    }
    mmpkt_close(&view);
    mmpkt_release(pkt);
}
static int stop_link(void) {
    if (!active)
        return 0;
#ifdef CONFIG_HALOW_AP_MODE
    int r = mmwlan_ap_disable();
#else
    int r = mmwlan_sta_disable();
#endif
    if (!r) {
        mmwlan_register_rx_pkt_ext_cb(ROLE, NULL, NULL);
        active = false;
        medium(true);
        xQueueReset(inbox);
    }
    return r;
}
bool duolink_active(void) { return active; }
void duolink_tick(void) {
    if (active && esp_timer_get_time() - last_command > 90000000LL)
        stop_link();
}
static int start_link(const char *ssid, const char *pass, const char *mac, uint16_t period) {
    if (active || strlen(pass) != 32 || strlen(ssid) > 31 || !decode(mac, peer, 6))
        return -1;
    if (!inbox)
        inbox = xQueueCreate(6, sizeof(delivery));
    if (!inbox)
        return -2;
#ifdef CONFIG_HALOW_AP_MODE
    if (mmwlan_override_max_tx_power(BENCH_AP_MAX_DBM) != MMWLAN_SUCCESS)
        return -5;
#endif
    xQueueReset(inbox);
    medium(false);
    state_event=-1;scan_hits=0;scan_rssi=0;ap_peer_state=0;
    if (mmwlan_register_rx_pkt_ext_cb(ROLE, receive, NULL) != MMWLAN_SUCCESS)
        return -4;
#ifdef CONFIG_HALOW_AP_MODE
    struct mmwlan_ap_args args = MMWLAN_AP_ARGS_INIT;
    if (period) args.beacon_interval_tus = period;
    args.op_class = 1;
    args.s1g_chan_num = 25;
    args.pri_bw_mhz = 1;
    args.max_stas = 1;
    args.sta_status_cb=ap_status;
#else
    struct mmwlan_sta_args args = MMWLAN_STA_ARGS_INIT;
    memcpy(args.bssid, peer, 6);
    struct mmwlan_scan_config scan_conf=MMWLAN_SCAN_CONFIG_INIT;
    scan_conf.dwell_time_ms=160;
    mmwlan_set_scan_config(&scan_conf);
    args.scan_interval_base_s=1;args.scan_interval_limit_s=3;
    args.scan_rx_cb=scanned;args.sta_evt_cb=event_cb;
#endif
    args.security_type = MMWLAN_SAE;
    args.pmf_mode = MMWLAN_PMF_REQUIRED;
    args.ssid_len = strlen(ssid);
    memcpy(args.ssid, ssid, args.ssid_len);
    strcpy(args.passphrase, pass);
    args.passphrase_len = strlen(pass);
#ifdef CONFIG_HALOW_AP_MODE
    int r = mmwlan_ap_enable(&args);
#else
    int r = mmwlan_sta_enable(&args, NULL);
#endif
    active = r == 0;
    if (!active){
        mmwlan_register_rx_pkt_ext_cb(ROLE, NULL, NULL);
        medium(true);
    }
    last_command = esp_timer_get_time();
    return r;
}
bool duolink_command(const char *s) {
    if (strncmp(s, "link", 4))
        return false;
    last_command = esp_timer_get_time();
    if (!strcmp(s, "linkboot")) {
        printf("LINK BOOT %d\n", (int)esp_reset_reason());
    } else if (!strcmp(s, "linkid")) {
        uint8_t mac[6] = {0};
        int r = mmwlan_get_vif_mac_addr(ROLE, mac);
        if(!r)memcpy(own,mac,6);
        printf("LINK ID %d ", r);
        for (int i = 0; i < 6; i++)
            printf("%02x", mac[i]);
        puts("");
    } else if (!strncmp(s, "linkstart ", 10)) {
        char ssid[32], pass[33], mac[13], period[8], extra;
        int fields = sscanf(s + 10, "%31s %32s %12s %7s %c", ssid, pass, mac, period, &extra);
        int r = -1;
        if (fields == 3) r = start_link(ssid, pass, mac, 0);
        else if (fields == 4 && strspn(period, "0123456789") == strlen(period)) {
            unsigned long tus = strtoul(period, NULL, 10);
            if (tus >= 100 && tus <= 1000) r = start_link(ssid, pass, mac, (uint16_t)tus);
        }
        printf("LINK START %d\n", r);
    } else if (!strncmp(s,"linkpeer ",9)) {
        int r=active && decode(s+9,peer,6)?0:-1;
        printf("LINK PEER %d\n",r);
    } else if (!strcmp(s, "linkstop")) {
        printf("LINK STOP %d\n", stop_link());
    } else if(!strcmp(s,"linkdiag")){
        struct mmwlan_vif_channel_info info={0};
        int r=mmwlan_get_vif_channel_info(ROLE,&info);
        printf("LINK DIAG %d %d %d %d %d %u %u\n",state_event,scan_hits,scan_rssi,ap_peer_state,r,info.s1g_chan_num,info.pri_bw_mhz);
    } else if (!strcmp(s, "linkstate")) {
        printf("LINK STATE %d %d\n", active, mmwlan_get_sta_state());
    } else if (!strcmp(s, "linkget") || !strcmp(s, "linkmeta")) {
        delivery m;
        if (active && xQueueReceive(inbox, &m, 0) == pdTRUE) {
            if (!strcmp(s, "linkmeta"))
                printf("LINK META %lu %lld %lu %d %d %d %d %d %d %d ",
                       (unsigned long)m.seq, m.callback_us, (unsigned long)m.driver_ms,
                       m.radio_fields, m.rssi, m.noise, m.frequency_units,
                       m.bandwidth, m.tid, m.vif);
            else printf("LINK DATA %lu ", (unsigned long)m.seq);
            for (unsigned i = 0; i < m.size; i++)
                printf("%02x", m.data[i]);
            puts("");
        } else
            puts("LINK EMPTY");
    } else if (!strncmp(s, "linkput ", 8)) {
        unsigned long seq;
        char hex[CHUNK * 2 + 1], extra;
        int r = -1;
        if (active && sscanf(s + 8, "%lu %256s %c", &seq, hex, &extra) == 2) {
            unsigned n = strlen(hex) / 2;
            uint8_t frame[14 + 9 + CHUNK];
            if (n && decode(hex, frame + 23, n)) {
                memcpy(frame, peer, 6);
                memcpy(frame + 6, own, 6);
                frame[12] = 0x88;
                frame[13] = 0xb5;
                memcpy(frame + 14, "DUO2", 4);
                memcpy(frame + 18, &seq, 4);
                frame[22] = n;
                /* This board boots its idle PHY before starting the AP. The SDK
                 * cannot infer the intended VIF in this configuration. */
                r=mmwlan_tx_wait_until_ready(1000);
                if(r==MMWLAN_SUCCESS){
                    struct mmpkt *pkt=mmwlan_alloc_mmpkt_for_tx(23+n,0);
                    if(!pkt)r=MMWLAN_NO_MEM;
                    else{
                        struct mmpktview *v=mmpkt_open(pkt);
                        mmpkt_append_data(v,frame,23+n);
                        mmpkt_close(&v);
                        struct mmwlan_tx_metadata meta=MMWLAN_TX_METADATA_INIT;
                        meta.vif=ROLE;
                        r=mmwlan_tx_pkt(pkt,&meta);
                    }
                }
            }
        }
        printf("LINK PUT %d\n", r);
    } else
        puts("LINK ERROR");
    fflush(stdout);
    return true;
}
