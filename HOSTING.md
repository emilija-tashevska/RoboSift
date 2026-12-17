# Run a private RoboSift scoring workspace

The browser, dataset importer, training export and scoring service run in one Docker container on a machine you control. A named Docker volume keeps the spending ledger, uploads, exports and generated assessments across container replacements. One deployment serves one owner. Compose reuses the named volume `robosift-training-state`. To keep using an existing state volume, set `ROBOSIFT_STATE_VOLUME` to its exact Docker volume name before startup. The public static demo can stay on its own host.

## Start the workspace

Install Docker Engine with Compose on a host with sufficient disk for your recordings. From this checkout on the host, run:

```sh
docker compose build
docker compose up -d
```

Open [the workspace](http://127.0.0.1:8766/) on that machine. Port 8766 binds to loopback. On a remote host, use `ssh -L 8766:127.0.0.1:8766 user@your-host` and open the same address in your browser. The bundled sample opens immediately. Fresh cloud assessments become available after you configure the key and budget.

## Enable paid scoring

Create a dedicated OpenAI project key. On the host, open a private environment file using `umask 077; touch .env; chmod 600 .env; "${EDITOR:-vi}" .env`. Put your key in **ROBOSIFT_OPENAI_API_KEY** and your own cumulative dollar ceiling in **ROBOSIFT_BUDGET_USD**. Docker passes the key only to the server. The file is excluded from both Git and the Docker build context. Host administrators can inspect the service environment.

Initialize the budget once on the mounted volume, then restart the service with the new settings:

```sh
docker compose run --rm workspace python live_scoring.py init-budget
docker compose up -d
docker compose exec workspace python live_scoring.py status
```

To change the ceiling, edit your environment file, run `docker compose run --rm workspace python live_scoring.py set-budget`, then run `docker compose up -d`. The recorded spending carries forward. Keep the named volume when stopping or rebuilding the service. A missing ledger disables paid scoring until an owner explicitly initializes one. Back up the volume and restore the latest ledger with it. Provider billing for other applications or keys is separate.

## Optional private HTTPS address

On the same host, put a TLS reverse proxy in front of the loopback port and preserve the original `Host` header. In the environment file set **ROBOSIFT_PUBLIC_ORIGIN** to the exact HTTPS origin and **ROBOSIFT_OWNER_PASSWORD** to a unique password of at least 16 characters. Run `docker compose up -d` to apply. The private workspace requires HTTP Basic authentication for every route, with username `owner`. Use a separate origin from any public demo. The upload handler accepts data sent from the workspace's own HTTPS origin.

## Storage and hosting choices

Use a durable local filesystem that supports SQLite transactions and locking, such as a named Docker volume on persistent host disk. Keep one replica per ledger. The image checks for a mounted state directory at startup, and the scorer verifies its ledger before each paid request. Ephemeral compute instances require a persistent disk for this deployment.

Hugging Face Docker Spaces currently require an eligible paid plan to create and their default disks are ephemeral. The Docker deployment above runs on your own machine or existing private server. [Spaces hardware and plans](https://huggingface.co/docs/hub/spaces-overview) · [Space storage](https://huggingface.co/docs/hub/spaces-storage)
