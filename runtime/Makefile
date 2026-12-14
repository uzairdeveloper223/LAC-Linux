CC ?= cc
CFLAGS ?= -O2 -g
CFLAGS += -std=gnu11 -Wall -Wextra -Wno-unused-parameter
LDLIBS += -lz -ldl

SRC := src/main.c src/lac_elf.c src/lac_shims.c src/lac_android.c src/lac_ndk.c
OBJ := $(SRC:.c=.o)

all: lac-runtime

lac-runtime: $(OBJ)
	$(CC) $(CFLAGS) -o $@ $(OBJ) $(LDLIBS)

src/%.o: src/%.c src/lac.h
	$(CC) $(CFLAGS) -c -o $@ $<

install: lac-runtime
	install -Dm755 lac-runtime $(DESTDIR)/usr/bin/lac-runtime

clean:
	rm -f $(OBJ) lac-runtime

.PHONY: all install clean
