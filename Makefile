.PHONY: install dev clean test lint run up down help

SHELL := /bin/bash
PYTHON := python3
PIP := pip3

# Colors
CYAN := \033[36m
GREEN := \033[32m
YELLOW := \033[33m
RESET := \033[0m

help: ## Show this help
	@echo ""
	@echo "  $(CYAN)Orka$(RESET) — Container orchestration for humans"
	@echo ""
	@echo "  $(GREEN)Setup:$(RESET)"
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "    $(CYAN)%-15s$(RESET) %s\n", $$1, $$2}'
	@echo ""

install: ## Install Orka
	$(PIP) install -e .

dev: ## Install Orka with dev dependencies
	$(PIP) install -e ".[dev]"

clean: ## Clean build artifacts
	rm -rf build/ dist/ *.egg-info .pytest_cache .mypy_cache .ruff_cache
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true

test: ## Run tests
	$(PYTHON) -m pytest tests/ -v --tb=short

lint: ## Run linting
	$(PYTHON) -m ruff check orka/
	$(PYTHON) -m mypy orka/

format: ## Format code
	$(PYTHON) -m ruff format orka/

up: ## Start Orka daemon
	orka up

down: ## Stop Orka daemon
	orka down

status: ## Show Orka status
	orka status

dashboard: ## Open web dashboard
	orka dashboard

quick-start: install ## Install and run quick start demo
	@echo ""
	@echo "  $(GREEN)✓ Orka installed successfully!$(RESET)"
	@echo ""
	@echo "  Get started:"
	@echo "    $(CYAN)orka up$(RESET)              Start the daemon"
	@echo "    $(CYAN)orka deploy -f examples/hello-world.yaml$(RESET)"
	@echo "    $(CYAN)orka apps$(RESET)             List running apps"
	@echo "    $(CYAN)orka dashboard$(RESET)        Open web UI"
	@echo ""
