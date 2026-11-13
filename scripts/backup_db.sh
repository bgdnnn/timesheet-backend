#!/bin/bash

# Dumps contain personal data: owner-only files (the backend reading them runs as the same user)
umask 077

# Configuration
BACKUP_DIR="/srv/backups/timesheet"
DB_NAME="timesheet"
DB_USER="timesheet"

# Extract password from .env file
ENV_FILE="/srv/timesheet-backend/.env"
DB_URL=$(grep "^DATABASE_URL=" "$ENV_FILE" | cut -d '=' -f2-)
RAW_PASS=$(echo "$DB_URL" | sed -E 's/.*:\/\/.*:(.*)@.*/\1/')
DB_PASS=$(python3 -c "import urllib.parse, sys; print(urllib.parse.unquote(sys.argv[1]))" "$RAW_PASS")

# Skip the run when the data is identical to the last backup that reached Google Drive.
# Pass --force to back up anyway (state file holds the fingerprint of that last upload).
FORCE=0
[ "$1" = "--force" ] && FORCE=1
STATE_FILE="/srv/backups/timesheet/.db_last_upload.sha256"

TIMESTAMP=$(date +%Y%m%d_%H%M%S)
BACKUP_FILE="$BACKUP_DIR/${DB_NAME}_$TIMESTAMP.sql"
RETENTION_DAYS=30

# Create backup directory if it doesn't exist
mkdir -p "$BACKUP_DIR"

PYTHON_BIN="/srv/timesheet-backend/.venv/bin/python3"
ALERT_SCRIPT="/srv/timesheet-backend/scripts/send_backup_alert.py"
LOG_FILE="$BACKUP_DIR/backup.log"

send_alert() {
    local err_msg="$1"
    echo "Sending failure alert email..."
    if [ -f "$ALERT_SCRIPT" ]; then
        "$PYTHON_BIN" "$ALERT_SCRIPT" --job "Timesheet Database Backup (Local)" --error "$err_msg" --log-file "$LOG_FILE"
    fi
}

# Perform backup
echo "Starting backup of $DB_NAME to $BACKUP_FILE..."
if PGPASSWORD="$DB_PASS" pg_dump -h localhost -U "$DB_USER" "$DB_NAME" > "$BACKUP_FILE"; then
    # Fingerprint of the data: pg_dump adds a random \restrict/\unrestrict key to every dump, ignore it.
    DB_FP=$(grep -v -E '^\\(un)?restrict ' "$BACKUP_FILE" | sha256sum | cut -d' ' -f1)
    if [ "$FORCE" -eq 0 ] && [ -f "$STATE_FILE" ] && [ "$(cut -d' ' -f1 "$STATE_FILE")" = "$DB_FP" ]; then
        rm -f "$BACKUP_FILE"
        echo "No changes in the database since the last uploaded backup ($(cut -d' ' -f2- "$STATE_FILE")). Skipped."
        exit 0
    fi
    echo "Backup successful! Compressing..."
    if gzip -f "$BACKUP_FILE"; then
        echo "Compression complete: ${BACKUP_FILE}.gz"
        
        # Clean up old local dumps: keep the 14 most recent (= 7 days at 2 runs/day). Only regular
        # timesheet_YYYYMMDD_HHMMSS.sql.gz dumps are touched; special ones (e.g. *_preaudit) are left alone.
        echo "Cleaning up old local dumps (keeping 14 most recent)..."
        ls -t "$BACKUP_DIR"/${DB_NAME}_[0-9]*_[0-9]*.sql.gz 2>/dev/null | tail -n +15 | xargs -r rm
        echo "Cleanup complete."

        # Off-site copy: encrypted (same passphrase as the weekly archive), uploaded to Drive folder
        # timesheet_backups/db. Decrypt with: gpg -d file.sql.gz.gpg > file.sql.gz (BACKUP_PASSPHRASE in .env)
        USER_TOKEN="/srv/timesheet-backend/gdrive-token.json"
        GDRIVE_DB_FOLDER_ID="1cLcjihuleI0qFPhIuY61fwPum5QJqkpc"
        DRIVE_KEEP=60   # 30 days at 2 runs/day
        BACKUP_PASSPHRASE=$(grep "^BACKUP_PASSPHRASE=" "$ENV_FILE" | cut -d '=' -f2-)
        ENCRYPTED_FILE="${BACKUP_FILE}.gz.gpg"
        UPLOAD_STATUS=0
        if [ -z "$BACKUP_PASSPHRASE" ]; then
            echo "ERROR: BACKUP_PASSPHRASE missing from .env. Refusing to upload an unencrypted dump."
            send_alert "BACKUP_PASSPHRASE missing from .env; database dump NOT uploaded to Google Drive."
            UPLOAD_STATUS=1
        elif [ ! -f "$USER_TOKEN" ]; then
            echo "ERROR: Google Drive token not found ($USER_TOKEN). Dump kept locally only."
            send_alert "Google Drive token missing; database dump NOT uploaded to Google Drive."
            UPLOAD_STATUS=1
        elif ! gpg --batch --yes --pinentry-mode loopback --symmetric --cipher-algo AES256 \
                --passphrase-fd 3 -o "$ENCRYPTED_FILE" "${BACKUP_FILE}.gz" 3<<<"$BACKUP_PASSPHRASE"; then
            echo "ERROR: Failed to encrypt database dump"
            send_alert "GPG encryption of the database dump failed; Google Drive upload skipped."
            UPLOAD_STATUS=1
        elif ! "$PYTHON_BIN" /srv/timesheet-backend/scripts/upload_gdrive.py "$ENCRYPTED_FILE" "$GDRIVE_DB_FOLDER_ID" "$USER_TOKEN" "$DRIVE_KEEP" ".sql.gz"; then
            echo "ERROR: Google Drive upload of database dump failed"
            send_alert "Google Drive upload of the database dump failed. See recent log excerpt below."
            UPLOAD_STATUS=1
        fi
        rm -f "$ENCRYPTED_FILE"
        if [ $UPLOAD_STATUS -eq 0 ]; then
            echo "$DB_FP $(date -u '+%Y-%m-%d %H:%M UTC') $(basename "${BACKUP_FILE}.gz")" > "$STATE_FILE"
        fi
        exit $UPLOAD_STATUS
    else
        echo "Compression failed!"
        send_alert "Database dump succeeded, but gzip compression failed for $BACKUP_FILE."
        exit 1
    fi
else
    echo "Backup failed!"
    rm -f "$BACKUP_FILE"
    send_alert "PostgreSQL pg_dump failed while dumping database '$DB_NAME'."
    exit 1
fi
