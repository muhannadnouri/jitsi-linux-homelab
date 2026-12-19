# Security and host accounts

Jitsi's internal authentication requires an authenticated host to start a meeting. Guests may join the meeting after it has been started, subject to room protections. Set `ENABLE_GUESTS=0` if every participant should have an account. The initial deployment does not include an anonymous host account.

## Create a meeting host

Run this from the project directory after the containers have started:

```bash
sudo docker compose exec prosody prosodyctl \
  --config /run/prosody/config/prosody.cfg.lua adduser host@meet.jitsi
```

Enter a strong, unique password when prompted. `host` is an example username; the account's internal Prosody domain is `meet.jitsi` regardless of its public web domain. Use the username and password when Jitsi asks you to authenticate; use `host@meet.jitsi` if prompted for a full identifier. The password is for the meeting host, separate from the generated service credentials.

The `adduser` command is interactive. For automated account provisioning, see the upstream [Jitsi authentication guide](https://jitsi.github.io/handbook/docs/devops-guide/devops-guide-docker/#authentication) and [Prosody account creation](https://prosody.im/doc/creating_accounts).

## List, change and remove host accounts

```bash
sudo docker compose exec prosody find /var/lib/prosody/data/meet%2ejitsi/accounts \
  -type f -exec basename '{}' .dat ';'

sudo docker compose exec prosody prosodyctl \
  --config /run/prosody/config/prosody.cfg.lua passwd host@meet.jitsi

sudo docker compose exec prosody prosodyctl \
  --config /run/prosody/config/prosody.cfg.lua unregister host meet.jitsi
```

Use the last command only for an account you intend to delete. A meeting already in progress may need moderator action to remove someone. Prosody's [user-management documentation](https://prosody.im/doc/prosodyctl) describes the account operations.

## Run a private meeting

- Create a unique room name and sign in as its host.
- Share the URL with invited participants.
- Enable the lobby or set a room password using meeting security controls where supported. Check moderator controls and admit only intended participants.
- End the meeting when it is finished. Treat room names and links as private invitations; links are not a substitute for admission controls.

## Protect the deployment

- Keep `.env`, all `config/` contents and `backups/` on private storage. A backup contains the service credentials and certificate keys.
- Restrict public access to the documented web and media ports. Never expose internal control interfaces.
- Pinned releases give repeatable deployments. Review and apply security fixes through the [update procedure](CONFIGURATION.md#update-and-rollback).
- Third-party analytics, JaaS integrations, optional recording and transcription are disabled in the supplied configuration. Explicit JVB candidates and disabled P2P/external STUN reduce unintended external discovery traffic. DNS, certificate issuance and any intentionally configured TURN service still involve external infrastructure.
- TLS protects connections to the service. If participant-to-participant end-to-end encryption is necessary, use Jitsi's supported in-meeting E2EE option and verify client compatibility.

## Before publishing the repository

Review the tracked files and staging area for generated `.env` files, backups, certs, logs, real domain names, home paths, usernames and IP addresses. Verify that `.gitignore` covers runtime files. Never paste full `docker compose config` output, container inspection, account files, or unsanitized meeting logs into public issues. All examples here use documentation addresses and fictional names.
