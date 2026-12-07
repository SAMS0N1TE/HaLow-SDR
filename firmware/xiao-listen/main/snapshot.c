#include "sdkconfig.h"
#if CONFIG_BENCH_PHY_SNAPSHOTS
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_timer.h"
#include "esp_system.h"
#include "esp_attr.h"
#include "esp_rom_crc.h"
#include "mmwlan.h"
#define mmdrv_set_channel mmint_mmdrv_set_channel
#include "mmdrv.h"
#define morse_trns_claim mmint_morse_trns_claim
#define morse_trns_release mmint_morse_trns_release
#define morse_trns_read_multi_byte mmint_morse_trns_read_multi_byte
#define morse_trns_read_le32 mmint_morse_trns_read_le32
#define morse_trns_write_le32 mmint_morse_trns_write_le32
#include "driver/transport/morse_transport.h"

// Remember the live SDK transport instance created during mmwlan_boot.
static struct driver_data *radio;
morse_error_t __real_mmint_morse_trns_start(struct driver_data *);
morse_error_t __wrap_mmint_morse_trns_start(struct driver_data *d)
{
    morse_error_t status = __real_mmint_morse_trns_start(d);
    if (status == MORSE_SUCCESS) radio = d;
    return status;
}

struct counters {
    uint32_t stf, ltf, freq;
    uint64_t timestamp;
};

static bool poll(struct counters *c)
{
    struct mmwlan_morse_stats *s = mmwlan_get_morse_stats(2, false);
    if (!s) return false;
    unsigned flags = 0, pos = 0;
    size_t size = s->len >= 4 ? s->len - 4 : 0;
    while (pos + 4 <= size) {
        uint16_t tag, n;
        memcpy(&tag, s->buf+pos, 2);
        memcpy(&n, s->buf+pos+2, 2);
        pos += 4;
        if (!n || pos+n > size) break;
        switch (tag) {
        case 0x3007: if (n==4) {memcpy(&c->freq,s->buf+pos,4); flags|=1;} break;
        case 0x3013: if (n==4) {memcpy(&c->stf,s->buf+pos,4); flags|=2;} break;
        case 0x3014: if (n==4) {memcpy(&c->ltf,s->buf+pos,4); flags|=4;} break;
        case 0x3015: if (n==8) {memcpy(&c->timestamp,s->buf+pos,8); flags|=8;} break;
        }
        pos += n;
    }
    mmwlan_free_morse_stats(s);
    return flags==15 && pos==size;
}

// Firmware 1.17.9 only. Verified against the SDK statistics response across
// channels; read both live and frozen copies to detect trigger races.
struct raw_counts { uint32_t stf, ltf; uint64_t timestamp; };
static bool read_counts(struct raw_counts *c)
{
    morse_trns_claim(radio);
    bool ok = morse_trns_read_multi_byte(radio,0x80303530,(uint8_t *)c,sizeof *c)==MORSE_SUCCESS;
    morse_trns_release(radio);
    return ok;
}

enum { REGION_START=0x8030932c, REGION_BYTES=7200 };
static uint32_t candidate[REGION_BYTES/4];

static bool fast_capture(unsigned trial, uint32_t hz, bool want_hit)
{
    struct counters public_stats;
    struct raw_counts prev,now,after;
    if (!poll(&public_stats) || public_stats.freq!=hz || !read_counts(&prev)) return false;
    printf("SYNC %lld\n",esp_timer_get_time());
    int64_t began=esp_timer_get_time(),stable=began,last=began;
    unsigned rejected=0;
    while (esp_timer_get_time()-began<6000000) {
        int64_t polled=esp_timer_get_time();
        if (!read_counts(&now)) return false;
        int64_t got=esp_timer_get_time();
        unsigned type=now.ltf!=prev.ltf ? 2 : (now.stf!=prev.stf ? 1 : 0);
        if (type) stable=got;
        bool hit=type==2 || (type==1 && got-began>1200000);
        if (want_hit ? hit : (!type && got-stable>=5000)) {
            morse_trns_claim(radio);
            uint32_t engine[4]={0}, end_cursor=0;
            bool regs=morse_trns_read_multi_byte(radio,0x10088044,(uint8_t *)engine,sizeof engine)==MORSE_SUCCESS;
            int64_t start=esp_timer_get_time();
            bool ok=morse_trns_read_multi_byte(radio,REGION_START,(uint8_t *)candidate,REGION_BYTES)==MORSE_SUCCESS;
            int64_t end=esp_timer_get_time();
            regs=regs && morse_trns_read_le32(radio,0x10088050,&end_cursor)==MORSE_SUCCESS;
            morse_trns_release(radio);
            if (!ok || !read_counts(&after)) return false;
            if (!want_hit && (after.stf!=now.stf || after.ltf!=now.ltf)) {
                prev=after; last=stable=esp_timer_get_time();rejected++;continue;
            }
            printf("ENGINE %u %d %08lx %lu %08lx %lu %lu\n",trial,regs,(unsigned long)engine[0],
                   (unsigned long)engine[1],(unsigned long)engine[2],(unsigned long)engine[3],(unsigned long)end_cursor);
            printf("FAST %u %lu %u %lld %lld %lld %lld %lld %lld %lu %lu %lu %lu %lu %lu %llu %u\n",
                   trial,(unsigned long)hz,type,last,polled,got,start,end,got-stable,
                   (unsigned long)prev.stf,(unsigned long)now.stf,(unsigned long)after.stf,
                   (unsigned long)prev.ltf,(unsigned long)now.ltf,(unsigned long)after.ltf,
                   (unsigned long long)now.timestamp,rejected);
            const uint8_t *data=(const uint8_t *)candidate;
            static const char hex[]="0123456789abcdef";
            for(unsigned off=0;off<REGION_BYTES;off+=200) {
                char row[401];
                for(unsigned j=0;j<200;j++) {row[j*2]=hex[data[off+j]>>4];row[j*2+1]=hex[data[off+j]&15];}
                row[400]=0;printf("FASTROW %u %u %s\n",trial,off,row);
            }
            printf("FASTCRC %u %08lx\n",trial,(unsigned long)esp_rom_crc32_le(0,data,REGION_BYTES));
            return true;
        }
        prev=now;last=polled;
        if (got-polled>50000) vTaskDelay(1);
    }
    printf("NO_ELIGIBLE %u %u\n",trial,rejected);
    return true;
}

void snapshot_run(void)
{
    printf("SNAP_READY driver=%d\n",radio!=NULL);
    if (!radio) return;
    // Interleave tuning steps and repeat them in reverse order to test spectral translation.
    const uint32_t centers[]={914187500,914437500,914312500,914562500,914375000,
                              914562500,914312500,914437500,914187500,914375000};
    for(unsigned i=0;i<sizeof centers/sizeof centers[0];i++) {
        if(mmdrv_set_channel(centers[i],0,1,1,false)!=MMWLAN_SUCCESS) break;
        vTaskDelay(pdMS_TO_TICKS(120));
        for(unsigned n=0;n<2;n++) {
            if(!fast_capture(i*2+n,centers[i],((i+n)&1)!=0)) {puts("FAST_FAILED");return;}
        }
    }
}
#endif
