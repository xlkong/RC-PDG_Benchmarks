# Emulated-target experiment build (RTEMS 6 / sparc leon3)
RTEMS_PREFIX ?= $(HOME)/rtems-tools
BSP         ?= leon3
QEMU        ?= qemu-system-sparc
export PKG_CONFIG_PATH := $(RTEMS_PREFIX)/lib/pkgconfig
PC          = sparc-rtems6-$(BSP)
CC          = $(RTEMS_PREFIX)/bin/sparc-rtems6-gcc
CFLAGS      = -O2 -Wall -std=c11 $(shell pkg-config --cflags $(PC))
LDFLAGS     = $(shell pkg-config --libs $(PC))

app.exe: app.c engine.c tables.h
	$(CC) $(CFLAGS) -o $@ app.c engine.c $(LDFLAGS)

run: app.exe
	$(QEMU) -M leon3_generic -kernel app.exe -nographic -serial mon:stdio

clean:
	rm -f app.exe
