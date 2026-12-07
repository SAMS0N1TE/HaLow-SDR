#pragma once
#include <stdbool.h>
bool duolink_command(const char *line);
bool duolink_active(void);
void duolink_tick(void);
