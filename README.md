# VAY Drive

A self-hosted file manager for one owner. Upload from a browser, organize files in folders, and recover items from Trash. The interface uses plain HTML, CSS, and JavaScript served by FastAPI. All assets are local.

## Run locally

Install Git, Python 3.12, and Docker with Compose v2. On Windows, start Docker Desktop in Linux container mode and run these commands in PowerShell.

```powershell
git clone https://github.com/ohi07/VAY-Drive.git
cd VAY-Drive
py -3.12 scripts/init_env.py
docker compose up -d --build --wait
Select-String '^DRIVE_PASSWORD=' .env
```

On macOS or Linux, use `python3 scripts/init_env.py` and `grep '^DRIVE_PASSWORD=' .env` in place of the two PowerShell-specific commands. The first build compiles MinIO from source and downloads Go modules, so allow extra time and disk space.

Open [http://127.0.0.1:8080](http://127.0.0.1:8080) and enter the value after `DRIVE_PASSWORD=`. Keep this terminal output and the generated `.env` private. The setup script refuses to overwrite an existing configuration.

- Stop with `docker compose stop`. Resume with `docker compose start`.
- Check [health](http://127.0.0.1:8080/health) or run `docker compose ps`. If startup fails, inspect `docker compose logs --tail=60 drive minio redis`.
- To confirm a complete upload and recovery cycle, run `py -3.12 scripts/smoke.py` on Windows or `python3 scripts/smoke.py` on macOS/Linux. This needs 6 MiB free and removes its own test file.

## Using the drive

Drop one or more files onto My drive or open a folder first to upload directly into it. Duplicate filenames are allowed. Each upload has a unique object key. Select the filename to download, the star to favorite, or the pencil to rename or move a file.

Search from My drive to include files inside folders. Starred and Trash have separate search scopes. Files in Trash retain their original folder and use space until permanently deleted. Restore them before opening them again. To delete a folder, move or permanently delete all of its files, including trashed items.

## Storage and configuration

| Service | Responsibility | Persistence |
| --- | --- | --- |
| FastAPI + SQLite | File metadata, folder membership, quota and trash state | `catalog` volume |
| MinIO | File bytes under UUID keys in the private `vay-drive` bucket | `objects` volume |
| Redis | Session keys with a 12-hour lifetime and sign-in throttling | Ephemeral |

The default limit is 256 MiB per file and 5 GiB total. Edit `MAX_FILE_MIB` and `CAPACITY_MIB` in `.env`, then run `docker compose up -d --wait`. These are application limits. Leave room for temporary upload files, the catalog and object storage overhead. The server spools uploads larger than 1 MiB to temporary disk, checks quota again under a SQLite write lock, and streams downloads in 128 KiB chunks.

Back up both named volumes together with the stack stopped. Keep a protected copy of the matching configuration. **Running `docker compose down -v` removes the drive's data volumes.** SQLite and MinIO have separate transactions. A crash mid-write could leave an orphaned object. Keep independent backups of important files.

## Deployment scope

This first version is for a trusted personal computer. Only the web port is bound to host loopback. Compose uses a dedicated MinIO instance and shares its administrator credentials with the app for bucket initialization. The [MinIO community server](https://github.com/minio/minio) is archived. The build pins [its October 2025 source release](https://github.com/minio/minio/releases/tag/RELEASE.2025-10-15T17-29-55Z).

Keep this setup local. Before remote use, review the storage backend and maintenance status, use scoped object-store credentials, configure HTTPS and secure cookies, and review proxy limits and client-IP handling. For a password change, update `DRIVE_PASSWORD`, run `docker compose up -d --wait`, then restart Redis to invalidate existing sessions. The app has no public links, multi-user isolation, nested directories, file version history, or client-side encryption.

## Development

From an activated Python 3.12 virtual environment, run the following commands.

```sh
python -m pip install -r requirements-dev.txt
python -m unittest discover -v
```

Unit tests use a temporary SQLite database, an in-memory object store, and fakeredis. The smoke test uses the running local HTTP service. No Node build step is required.

[OpenAPI schema](http://127.0.0.1:8080/openapi.json) is available while the server runs. Send `X-VAY-Drive: 1` on every write and keep the session cookie returned by login. Uploads take the raw file body with a known Content-Length.

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/login`, `/api/logout` | Sign in with JSON field `password` or end the session |
| GET | `/api/drive` | List files, folders and usage |
| POST | `/api/folders` | Create a folder with JSON field `name` |
| DELETE | `/api/folders/{id}` | Remove an empty folder |
| PUT | `/api/files?name=...&folder=...` | Upload bytes, omitting folder for root |
| GET | `/api/files/{id}` | Download an active file |
| PATCH | `/api/files/{id}` | Update name, folder, starred or trashed |
| DELETE | `/api/files/{id}` | Permanently delete a trashed file |
