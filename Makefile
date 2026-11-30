# CS 3404 Capstone: webshell
# Student: Christian Dennis (3729509)
#
#   make            build ./webshell with the required strict flags and sanitizers
#   make release    build ./webshell-release (-O2, no sanitizers) for benchmarking
#   make test       build, then run the automated test suite
#   make demo-slow  prove send_would_block under a slow reader
#   make package    create cs3404_capstone_3729509.tar.gz for D2L
#   make clean      remove build output

CC       := gcc
CFLAGS   := -std=c11 -Wall -Wextra -Werror -pedantic -g -fsanitize=address,undefined -pthread
LDFLAGS  := -fsanitize=address,undefined -pthread

RELEASE_CFLAGS  := -std=c11 -Wall -Wextra -Werror -pedantic -O2 -g -pthread
RELEASE_LDFLAGS := -pthread

PACKAGE_NAME := cs3404_capstone_3729509
SRCS         := $(wildcard src/*.c)
OBJS         := $(SRCS:src/%.c=build/debug/%.o)
RELEASE_OBJS := $(SRCS:src/%.c=build/release/%.o)

.PHONY: all release test demo-slow package clean

all: webshell

webshell: $(OBJS)
	$(CC) $(OBJS) $(LDFLAGS) -o $@

webshell-release: $(RELEASE_OBJS)
	$(CC) $(RELEASE_OBJS) $(RELEASE_LDFLAGS) -o $@

release: webshell-release

build/debug/%.o: src/%.c | build/debug
	$(CC) $(CFLAGS) -MMD -MP -c $< -o $@

build/release/%.o: src/%.c | build/release
	$(CC) $(RELEASE_CFLAGS) -MMD -MP -c $< -o $@

build/debug build/release:
	mkdir -p $@

build/debug/cache_test: tests/cache_test.c build/debug/cache.o | build/debug
	$(CC) $(CFLAGS) -Isrc tests/cache_test.c build/debug/cache.o $(LDFLAGS) -o $@

test: webshell build/debug/cache_test
	./build/debug/cache_test
	python3 -m unittest discover -s tests -p 'test_*.py' -v

demo-slow: webshell
	python3 tests/slow_client_demo.py

package: clean
	rm -rf /tmp/$(PACKAGE_NAME) $(PACKAGE_NAME).tar.gz
	mkdir -p /tmp/$(PACKAGE_NAME)
	rsync -a \
		--exclude '.git' \
		--exclude '.gitignore' \
		--exclude '.gitattributes' \
		--exclude '.local' \
		--exclude 'build' \
		--exclude 'webshell' \
		--exclude 'webshell-release' \
		--exclude 'access.log' \
		--exclude '*.tar.gz' \
		--exclude 'docs' \
		--exclude 'viz' \
		--exclude 'secret.txt' \
		--exclude '*:Zone.Identifier' \
		--exclude 'tests/__pycache__' \
		./ /tmp/$(PACKAGE_NAME)/
	tar -C /tmp -czf $(PACKAGE_NAME).tar.gz $(PACKAGE_NAME)
	@ls -lh $(PACKAGE_NAME).tar.gz
	@echo "Upload only $(PACKAGE_NAME).tar.gz to D2L (not the full working tree)."

clean:
	rm -rf build webshell webshell-release

-include $(OBJS:.o=.d) $(RELEASE_OBJS:.o=.d)
