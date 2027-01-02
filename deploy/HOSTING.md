# Hosting the EMSE prototype on this laptop

The prototype runs on the laptop with waitress (`serve.py`) and the portable MySQL 8.4 at
`C:\Users\Musa\mysql-portable`. Other people on the same network open it in a browser.

## 1. One-time setup

1. Dependencies (waitress is in `requirements.txt`):

   ```powershell
   .venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

2. Settings live in `.env` in the project folder (git-ignored; template: `.env.example`).
   `database\create-app-user.ps1` creates the MySQL account `emse` (rights on the `emse`
   database only, random password) and writes `.env` with that URL, a random
   `EMSE_SECRET_KEY` and `EMSE_ARTIFACT_ROOT`. Run it again to rotate the MySQL password.
   MySQL must be running.

   ```powershell
   powershell -ExecutionPolicy Bypass -File database\create-app-user.ps1
   ```

   `serve.py` refuses to start without a real `EMSE_SECRET_KEY`. Changing the key logs everyone out.

3. Autostart, nightly backup and firewall rule. In an **administrator** PowerShell, in the project folder:

   ```powershell
   powershell -ExecutionPolicy Bypass -File deploy\install-hosting.ps1
   ```

   This installs MySQL as the `MySQL84` Windows service (automatic start), registers the
   `EMSE prototype` scheduled task (runs `serve.py --log logs\emse.log` 30 s after boot as your account,
   before anyone logs in, restarted every minute if it stops), registers the `EMSE backup` task
   (checks every hour whether the daily backup is due) and adds the firewall rule. Skip parts with `-SkipMySql`, `-SkipApp`,
   `-SkipBackup`, `-SkipFirewall`. Undo everything with `deploy\uninstall-hosting.ps1`.

## 2. Start, stop, check

| What | Command |
|------|---------|
| Start the app | `Start-ScheduledTask -TaskName "EMSE prototype"` |
| Stop the app | `Stop-ScheduledTask -TaskName "EMSE prototype"` |
| Restart after a code, template or `.env` change | stop, then start |
| App log | `Get-Content logs\emse.log -Tail 50` |
| MySQL | `Start-Service MySQL84` / `Stop-Service MySQL84` (administrator) |
| Is it up? | `Test-NetConnection 127.0.0.1 -Port 8000` |
| Run by hand instead (testing) | `.venv\Scripts\python.exe serve.py` |
| Development server | `python wsgi.py` (debug, 127.0.0.1:5000 only, never for others) |

The task runs Python directly, so stopping the task ends the app; no administrator needed.
Run the app by hand only while the task is stopped: both use port 8000 and `logs\emse.log`.
If something else still holds the port, end it from an administrator PowerShell:

```powershell
Stop-Process -Id (Get-NetTCPConnection -LocalPort 8000 -State Listen).OwningProcess -Force
```

Once MySQL is a service, do not also start `mysqld.exe` by hand: both would use the same data folder.

The laptop has to be on and awake. Under Settings > System > Power, set "When plugged in, put my
device to sleep after" to Never while you host, and keep it plugged in.

## 3. How others reach it (same Wi-Fi or LAN)

1. Find the laptop's address: `ipconfig`, the IPv4 Address of the Wi-Fi adapter, e.g. `192.168.1.23`.
2. Others open `http://192.168.1.23:8000` on the same network.
3. The firewall rule (`EMSE prototype (TCP 8000)`) allows port 8000 only from the local subnet and
   only on networks marked **Private**. Mark your own Wi-Fi as Private: Settings > Network & internet >
   Wi-Fi > (your network) > Network profile type > Private. On a Public network (café, campus guest
   Wi-Fi) the rule stays closed, which is what you want there.
4. The address can change when the router hands out a new one. For a fixed address, reserve one
   for the laptop in the router's DHCP settings.

Things that stop it working: campus or eduroam Wi-Fi often blocks device-to-device traffic
("client isolation"), so a phone hotspot or a home router is more reliable for a demo. A VPN on the
laptop can also hide it from the LAN.

MySQL itself is not reachable from the network: `my.ini` has `bind-address=127.0.0.1` and there is
no firewall rule for 3306. Keep it that way.

## 4. Beyond the LAN

For demos, a Cloudflare quick tunnel gives a public `https://` address that works from any
network. It needs no account, router change or project change. With the app running:

    cloudflared tunnel --url http://localhost:8000

Open the `https://….trycloudflare.com` address it prints. `Ctrl+C` closes the tunnel, and the
next run gets a new address. There is no uptime guarantee, so test it before presenting.

Anyone with the address reaches the login page, and there is no limit on login attempts.
Use demo data only, and close the tunnel after the demo.

For longer use, pick one of these instead:

- **Private mesh VPN** (e.g. Tailscale or ZeroTier): only invited devices can reach the laptop.
  Each user installs the client.
- **Named Cloudflare Tunnel**: a fixed address on your own domain. Add the proxy settings
  (ProxyFix, secure cookies) and an access rule (e.g. Cloudflare Access with allowed emails).
- **Router port forwarding**: not recommended; exposes the laptop directly, no HTTPS.

## 5. Backups

`deploy\backup-emse.ps1` writes `backups\<yyyyMMdd-HHmmss>\` with:

- `emse.sql`: mysqldump of the whole `emse` database (tables, views, triggers, data) taken in one
  consistent transaction, so it is safe while the app runs;
- `artifacts.zip`: the trained model folder (`EMSE_ARTIFACT_ROOT`). The database rows point at
  these files, so the two belong together.

It keeps the newest 14 (`-Keep`). The `EMSE backup` task starts it every hour with `-IfDue`, which
backs up once a day, at or after the hour chosen in System Settings > Daily backup (02:00 unless
changed). If the laptop was off then, it runs once the laptop is on again. Installs from before
January 2027 need `deploy\install-hosting.ps1` run once more to get the hourly check. Run a backup
by hand before risky changes:

```powershell
powershell -ExecutionPolicy Bypass -File deploy\backup-emse.ps1
```

`backups\` sits on the same disk, so it does not survive a dead laptop. Copy backups elsewhere
from time to time (USB drive, or `-Dest` pointing at a synced folder such as OneDrive). Keep a copy
of `.env` somewhere private too; it is not in the backup because it holds the passwords.

### Restore

Stop the app first. This replaces the whole `emse` database:

```powershell
Stop-ScheduledTask -TaskName "EMSE prototype"
```
```powershell
cmd /c "C:\Users\Musa\mysql-portable\mysql-8.4.11-winx64\bin\mysql.exe -u root -h 127.0.0.1 -e ""DROP DATABASE IF EXISTS emse"" && C:\Users\Musa\mysql-portable\mysql-8.4.11-winx64\bin\mysql.exe -u root -h 127.0.0.1 --default-character-set=utf8mb4 < backups\<stamp>\emse.sql"
```
```powershell
Remove-Item -Recurse -Force app\ml_models\artifacts; Expand-Archive backups\<stamp>\artifacts.zip app\ml_models\artifacts
```
```powershell
Start-ScheduledTask -TaskName "EMSE prototype"
```

The `emse` MySQL account keeps its rights after a restore (grants are stored outside the database).

## 6. Before letting others in

- `database\rebuild.ps1` and `seed-demo` **drop** the database and the model files. Do not run them
  against the hosted data; take a backup first if you must.
- The demo accounts all use `Passw0rd!`. Change or deactivate them, or rebuild with `-NoDemo` and
  create a real admin with `flask --app wsgi create-admin`.
- MySQL `root` still has an empty password (local connections only). To set one, run
  `ALTER USER 'root'@'localhost' IDENTIFIED BY '...';` and pass `-Password` / `-RootPassword` to
  `rebuild.ps1`, `create-app-user.ps1` and `backup-emse.ps1` (for the backup task, edit its action).
