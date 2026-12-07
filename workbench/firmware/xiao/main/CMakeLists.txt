idf_component_register(SRCS "duolink.c" "lab.c" REQUIRES halow esp_timer esp_driver_gpio esp_driver_usb_serial_jtag)
target_link_options(${COMPONENT_LIB} INTERFACE "-Wl,--wrap=mmint_morse_trns_start")
