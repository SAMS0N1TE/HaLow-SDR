#include <stdio.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "mmhalow.h"
// esp-halow prefixes SDK-private driver symbols when it builds libmorse.
#define mmdrv_set_channel mmint_mmdrv_set_channel
#include "mmdrv.h"

#if CONFIG_BENCH_PHY_SNAPSHOTS
void snapshot_run(void);
#else
static void record(unsigned step, unsigned core)
{
    struct mmwlan_morse_stats *stats = mmwlan_get_morse_stats(core, false);
    if (!stats) {
        printf("STATS_FAILED %u %u\n", step, core);
        return;
    }
    // The SDK returns resp->data, but counts the preceding 4-byte status in hdr.len.
    if (stats->len < 4) {
        mmwlan_free_morse_stats(stats);
        puts("SHORT_STATS");
        return;
    }
    const unsigned payload_len = stats->len - 4;
    printf("STATS %u %u %u ", step, core, payload_len);
    for (unsigned i = 0; i < payload_len; i++) printf("%02x", stats->buf[i]);
    putchar('\n');
    mmwlan_free_morse_stats(stats);
}

#endif

void app_main(void)
{
    // Allow the USB console to reconnect before the first measurement.
    vTaskDelay(pdMS_TO_TICKS(3500));
    mmhal_init();
    mmwlan_init();
    const struct mmwlan_s1g_channel_list *channels =
        mmwlan_lookup_regulatory_domain(get_regulatory_db(), "US");
    if (!channels || mmwlan_set_channel_list(channels) != MMWLAN_SUCCESS) {
        puts("CHANNEL_LIST_FAILED");
        return;
    }
    struct mmwlan_boot_args boot = MMWLAN_BOOT_ARGS_INIT;
    int status = mmwlan_boot(&boot);
    printf("IDLE_BOOT %d\n", status);
    if (status != MMWLAN_SUCCESS) return;
    mmhalow_print_version_info();
    mmwlan_set_power_save_mode(MMWLAN_PS_DISABLED);
#if CONFIG_BENCH_PHY_SNAPSHOTS
    snapshot_run();
#else
    const uint32_t centers[] = {914500000, 915500000, 916500000, 915500000, 914500000,
                                914250000, 914750000, 914250000, 914750000};
    record(0, 0);
    record(0, 1);
    record(0, 2);
    for (unsigned i = 0; i < sizeof centers / sizeof centers[0]; i++) {
        status = mmdrv_set_channel(centers[i], 0, 1, 1, false);
        printf("TUNE %u %lu %d\n", i + 1, (unsigned long)centers[i], status);
        vTaskDelay(pdMS_TO_TICKS(1000));
        record(i + 1, 2);
    }
#endif
    printf("SHUTDOWN %d\n", mmwlan_shutdown());
    fflush(stdout);
}
