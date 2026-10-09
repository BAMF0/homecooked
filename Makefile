PREFIX  := $(HOME)/.local
BINDIR  := $(PREFIX)/bin
TOOLS   := tools

.PHONY: install uninstall list test

install:
	@for bin in $(TOOLS)/*; do \
		[ -f "$$bin" ] || continue; \
		name=$$(basename $$bin); \
		ln -sf "$$PWD/$$bin" "$(BINDIR)/$$name"; \
		echo "linked $$name -> $(BINDIR)/"; \
	done

uninstall:
	@for bin in $(TOOLS)/*; do \
		[ -f "$$bin" ] || continue; \
		name=$$(basename $$bin); \
		rm -f "$(BINDIR)/$$name"; \
		echo "removed $$name from $(BINDIR)/"; \
	done

list:
	@for bin in $(TOOLS)/*; do \
		[ -f "$$bin" ] || continue; \
		echo "$$(basename $$bin)"; \
	done

test:
	@python3 tests/test_ppa_autopkgtest.py
	@python3 tests/test_commit_review.py