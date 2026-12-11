# Define env variables
ENV ?= local
RUNTIME_ENVS = local feat1 dev staging prod
BUILD_ENV ?= local
BUILD_ENVS = local action deploy
IS_BUILD_ENV_VALID := $(filter $(BUILD_ENV), $(BUILD_ENVS))

# define directories
VENV_DIR = .venv
VENV_BIN = $(VENV_DIR)/bin
REQ_DIR = requirements
REQ_IN = $(REQ_DIR)/$(BUILD_ENV).in
REQ_TXT = $(REQ_DIR)/$(BUILD_ENV).txt
UV_INSTALL_SCRIPT = https://astral.sh/uv/install.sh

# Lambda
LAMBDA_SRC = lambda/functions
LAMBDA_PYTHON = 3.13
LAMBDA_PKG_SRC = $(wildcard lambda/*/*/*/src)
LAMBDA_TEST_DIRS = $(wildcard lambda/*/*/*/tests)
LAMBDA_BUILD_DIR = dist/lambda/.build-$(FUNCTION)
LAMBDA_WHEEL_DIR = dist/lambda/.wheel-$(FUNCTION)
LAMBDA_ZIP = dist/lambda/$(FUNCTION).zip
LAMBDA_FUNCTIONS = ingest-kafka

# Detect installed tools
IS_UV_INSTALLED := $(shell command -v uv || echo "")
IS_PIP_COMPILE_INSTALLED := $(shell command -v $(VENV_BIN)/pip-compile || echo "")


# The `ask` macro displays a prompt to the user, processes their input,
# and conditionally executes a command based on the response.
#
# Args:
#   1: The message to display to the user (e.g., a question).
#   2: The command to execute if the user responds with 'y' or 'Y'.
#   3: The message to display and exit if the user responds with 'n' or 'N'.
#
# Example usage:
#   $(call ask, "Installing dependency",echo "Installing dep..." && install,"Installation aborted.")
#
# Example output:
# > Installing dependency, are you sure? (y/n)
# > y
# > Installing dep...
#
# > Installing dependency, are you sure? (y/n)
# > n
# > Installation aborted
define ask
	echo "$(1) Are you sure? (y/n)"; \
	read choice; \
	if [ "$$choice" = "y" ] || [ "$$choice" = "Y" ]; then \
		$(2); \
	else \
		echo "$(3)"; \
		exit 0; \
	fi
endef

# Tasks
.PHONY: list_targets help init install_uv install install_hooks lock venv_dir venv check_env check_prod local_only install_deps test lint types build_deploy clean

list_targets: ### Internal command used for getting a list of commands for .PHONY
	@awk '/^[a-zA-Z_\-]+:/ {sub(/:/, ""); printf "%s ", $$1} END {print ""}' $(MAKEFILE_LIST)

help:
	@echo "Usage:\n    make \033[36m<target>\033[0m"
	@awk ' \
	BEGIN { \
		group = ""; \
	} \
	/^[#] Group:/ { \
		group = substr($$0, index($$0,$$3)); \
		print "\n" group " Commands:"; \
	} \
	/^[a-zA-Z_-]+:.*## / && !/###/ { \
		target = $$1; \
		description = substr($$0, index($$0, "##") + 3); \
		gsub(":", "", target); \
		printf "  \033[36m%-15s\033[0m %s\n", target, description \
	} \
	' $(MAKEFILE_LIST)


# Group: Setup
init: install ## Initialize the project, dependencies

install_uv: ## Install 'uv' if needed (this will install it globally)
	@echo "Installing 'uv'...";
	@curl -LsSf $(UV_INSTALL_SCRIPT) | sh;

install: check_env venv ## Install dependencies from the lockfile for the specified ENV
	@if [ -z $(IS_UV_INSTALLED) ]; then \
		$(call ask,\
			"'uv' is not installed. Proceeding will install to the global system.",\
			$(MAKE) install_deps,\
			"Cannot proceed without 'uv'. Exiting."\
		); \
	else \
		$(MAKE) install_deps; \
	fi;
	@$(MAKE) install_hooks

install_hooks: ## Install 'pre-commit' git hooks, only for local.
	@if [ $(ENV) == local ]; then \
		echo "Installing pre-commit git hooks..."; \
		$(VENV_BIN)/pre-commit install; \
	else \
		echo "Not a git repository. Skipping pre-commit hooks installation."; \
	fi

venv_dir:	### Create the venv dir if it DNE
	@mkdir -p $(VENV_DIR)

venv: venv_dir ### Create venv within specified env
	@if [ ! -d $(VENV_BIN) ]; then \
		echo "Creating virtual environment."; \
		uv venv $(VENV_DIR) --python '>=3.13,<3.14'; \
	fi;

check_env: ### Check if the passed in ENV is valid
	@if [ -z $(IS_BUILD_ENV_VALID) ]; then \
		echo "Invalid BUILD_ENV: '$(BUILD_ENV)'. Allowed values are: $(BUILD_ENVS)"; \
		exit 1; \
	fi

check_prod: ### Check if the env is prod
	@if [ $(ENV) == prod ]; then \
		echo "This can only be run on non-production environments."; \
		exit 1; \
	fi

local_only: ### Check if the env is prod
	@if [ $(ENV) != local ]; then \
		echo "This can only be run on the local environment."; \
		exit 1; \
	fi

install_deps: ### Install dependencies
	@uv sync;
	@echo "Installed dependencies";


# Group: Testing
test: ## Run automated tests
	@$(VENV_BIN)/pytest --cov=across_lambdas;

lint: ## Run linting
	@$(VENV_BIN)/pre-commit run --all-files;

types: ## Run type checks
	@MYPYPATH=$$(echo $(LAMBDA_PKG_SRC) | tr ' ' ':') $(VENV_BIN)/mypy --explicit-package-bases $(LAMBDA_PKG_SRC:%=%/across_lambdas) $(LAMBDA_TEST_DIRS);

# Group: Deployment
build_deploy: ## Build a Lambda zip into dist/lambda/<FUNCTION>.zip (FUNCTION=ingest-kafka)
	@if [ -z "$(filter $(FUNCTION),$(LAMBDA_FUNCTIONS))" ]; then \
		echo "Invalid FUNCTION: '$(FUNCTION)'. Allowed values are: $(LAMBDA_FUNCTIONS)"; \
		exit 1; \
	fi
	@rm -rf $(LAMBDA_BUILD_DIR) $(LAMBDA_WHEEL_DIR) && mkdir -p $(LAMBDA_BUILD_DIR)
	# Dependencies only: --no-emit-project is required, since the export would otherwise
	# list the function as a local path, which --only-binary rejects. The function is
	# built as a wheel and installed below.
	@uv export --package $(FUNCTION) --frozen --no-dev --no-editable --no-emit-project --quiet | \
		uv pip install \
			--no-compile-bytecode \
			--no-installer-metadata \
			--python-platform x86_64-manylinux2014 \
			--python $(LAMBDA_PYTHON) \
			--target $(abspath $(LAMBDA_BUILD_DIR)) \
			--only-binary :all: \
			--no-binary ingest-kafka-common \
		-r /dev/stdin
	@uv build --package $(FUNCTION) --wheel --out-dir $(LAMBDA_WHEEL_DIR) --quiet
	@uv pip install \
		--no-deps \
		--no-compile-bytecode \
		--no-installer-metadata \
		--python $(LAMBDA_PYTHON) \
		--target $(abspath $(LAMBDA_BUILD_DIR)) \
		$(LAMBDA_WHEEL_DIR)/*.whl
	@rm -f $(LAMBDA_ZIP) && cd $(LAMBDA_BUILD_DIR) && zip -qrX $(abspath $(LAMBDA_ZIP)) . -x .lock
	@rm -rf $(LAMBDA_BUILD_DIR) $(LAMBDA_WHEEL_DIR)
	@echo "Built $(LAMBDA_ZIP)"

# Group: Cleaning
clean: ## Clean virtual env
	@rm -rf $(VENV_DIR)
	@echo "Cleaned up environment."
