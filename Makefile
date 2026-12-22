# CS 3404 capstone — Christian Dennis, 3729509
#
#   make           ./webshell (sanitizers)
#   make release   ./webshell-release
#   make test      cache_test + Python suite
#   make demo-slow slow-client EAGAIN demo
#   make ui          rebuild viz dashboard (Node 18+)
#   make live        ui + python3 viz/run.py  (ARGS='--port …')
#   make stop        kill stale viz/run.py / ports 8088 8090
#   make package     D2L tarball (release + prebuilt ui)
#   make clean

CC       := gcc
CFLAGS   := -std=c11 -Wall -Wextra -Werror -pedantic -g -fsanitize=address,undefined -pthread
LDFLAGS  := -fsanitize=address,undefined -pthread

RELEASE_CFLAGS  := -std=c11 -Wall -Wextra -Werror -pedantic -O2 -g -pthread
RELEASE_LDFLAGS := -pthread

PACKAGE_NAME := cs3404_capstone_3729509
SRCS         := $(wildcard src/*.c)
OBJS         := $(SRCS:src/%.c=build/debug/%.o)
RELEASE_OBJS := $(SRCS:src/%.c=build/release/%.o)

NODE_BIN ?= $(HOME)/.local/node-v22.12.0-linux-x64/bin

.PHONY: all release test demo-slow ui live stop package clean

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

ui:
	PATH="$(NODE_BIN):$$PATH" bash -c 'cd viz/ui && npm install && npm run build'

live: ui
	python3 viz/run.py $(ARGS)

stop:
	-pkill -f '[v]iz/run.py' 2>/dev/null
	-fuser -k 8088/tcp 8090/tcp 2>/dev/null

package: clean release ui
	rm -rf /tmp/$(PACKAGE_NAME) $(PACKAGE_NAME).tar.gz
	mkdir -p /tmp/$(PACKAGE_NAME)
	rsync -a \
		--exclude '.git' \
		--exclude '.gitignore' \
		--exclude '.gitattributes' \
		--exclude '.local' \
		--exclude '.vscode' \
		--exclude '/build/' \
		--exclude '/webshell' \
		--exclude 'access.log' \
		--exclude '*.tar.gz' \
		--exclude 'docs' \
		--exclude 'secret.txt' \
		--exclude '*:Zone.Identifier' \
		--exclude '__pycache__' \
		--exclude '*.pyc' \
		--exclude 'viz/ui/node_modules' \
		--exclude 'viz/postman' \
		./ /tmp/$(PACKAGE_NAME)/
	tar -C /tmp -czf $(PACKAGE_NAME).tar.gz $(PACKAGE_NAME)
	@ls -lh $(PACKAGE_NAME).tar.gz

clean:
	rm -rf build webshell webshell-release

-include $(OBJS:.o=.d) $(RELEASE_OBJS:.o=.d)