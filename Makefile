.PHONY: up build down status logs restage dev
up:      ; ./scripts/platform.sh up
build:   ; ./scripts/platform.sh build
down:    ; ./scripts/platform.sh down
status:  ; ./scripts/platform.sh status
logs:    ; ./scripts/platform.sh logs
restage: ; ./scripts/platform.sh restage
