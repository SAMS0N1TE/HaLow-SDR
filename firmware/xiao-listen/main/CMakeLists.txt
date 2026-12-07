idf_component_register(SRCS "listen.c" "snapshot.c" REQUIRES halow esp_timer)
if(CONFIG_BENCH_PHY_SNAPSHOTS)
    target_link_options(${COMPONENT_LIB} INTERFACE "-Wl,--wrap=mmint_morse_trns_start")
endif()
