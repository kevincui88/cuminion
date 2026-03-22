.PHONY: build install run watch status cleanup

# Load .env if it exists
ifneq (,$(wildcard ./.env))
    include .env
    export
endif

build:
	docker build -t cuminion:latest .

install:
	pip install -e .

run:
	@echo "Usage: cuminion run <task description>"
	@echo "  Example: cuminion run 'Add unit tests for UserService.getUser method'"

watch:
	cuminion watch

status:
	cuminion status

cleanup:
	cuminion cleanup
