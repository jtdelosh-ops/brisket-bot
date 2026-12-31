# Brisket Bot

Follow a GE Profile Smart Indoor Smoker cook in Discord. One channel message shows the probe and cavity temperatures, cook clock, recent trend, graph and a pull-time guessing game. The host calls the finish. The bot never predicts a finish time or sends commands to the smoker.

<p align="center">
  <img src="docs/dashboard.png" width="510" alt="Example Discord dashboard with simulated temperature history and a pull-time leaderboard">
</p>

## Start on Windows

You need Python 3.13 with the Windows py launcher and Tk support, internet access and a smoker paired with SmartHQ. The monitor works on its own. For Discord sharing, you also need a personally owned Discord application and permission to install it on a server, or an administrator who can approve the invite.

1. Download or clone the repository into a writable folder. Run **SETUP.cmd** to create a local virtual environment and install the dependencies.
2. Sign in to the [SmartHQ Developer Portal](https://developer.smarthq.com/) with the same account as your smoker. In **Apps → Add app**, choose a unique app name and set the callback URL to exactly `http://127.0.0.1:8765/oauth/callback`. See [SmartHQ app registration](https://docs.smarthq.com/get-started/).
3. Run **RUN-MONITOR.cmd**. Enter the Client ID and Client Secret from that app in the masked window. Approve the browser prompt only if you accept SmartHQ's account-wide authorization. The app uses OAuth token exchanges and read-only device requests. Choose your smoker if prompted.
4. Compare the first reading in the local dashboard with the SmartHQ app. The monitor normally polls once per minute. For a local clock, run **OPEN-COOK-CLOCK.cmd**. For Discord, follow the setup below.
5. Keep the PC awake and the monitor and bot windows open. Ctrl+C in the monitor window stops data collection without changing the smoker. Keep official SmartHQ alerts enabled. The dashboard cannot update if the PC sleeps or the bot disconnects.

The local HTML dashboard includes a trend-based projection. Only the local monitor uses it. If a sensor is stale, Discord hides its current temperature and leaves a gap in the plot.

## Local cook clock

Open **OPEN-COOK-CLOCK.cmd** to see elapsed hours, minutes and seconds alongside the latest usable temperatures. The clock uses the time the meat went on, even when logging started later. Closing the clock does not reset it. It stores the log name and start and finish times in `.local/clock.json`. Use **Set start** to correct a local clock or select a new monitor log. If you restart the monitor during a cook, enter the original start date and time for the new log.

Before sharing, **Mark pulled** freezes elapsed time and starts a rest timer locally. The clock never posts to Discord. To share, run **/setup** with the same start time. While exactly one active Discord session matches this log, its start and **/finish** times take precedence. For a shared cook, use **/finish** in Discord. A local finish does not close the Discord guessing game.

## Discord Developer Portal

**Name** — Brisket Bot

**Description** — Follow the brisket from first smoke to the cutting board. Check live temperatures, see the cook graph, get stall alerts, and guess when the pitmaster will pull it. Closest guess wins bragging rights. 🥩

**Tags** — bbq, cooking, food, brisket, games

1. Create a dedicated app in the [Developer Portal](https://discord.com/developers/applications). Use Brisket-Bot.png as the optional icon. Use a personally owned app so your Discord account can run the host commands.
2. Under **Installation**, enable Guild Install. Choose Discord Provided Link. Under Guild Install add the bot and applications.commands scopes. Select View Channels, Send Messages, Embed Links and Attach Files. No Administrator permission is needed. User Install is unnecessary.
3. Under **Bot**, keep Require OAuth2 Code Grant and all privileged intents off. Leave Interactions Endpoint URL empty. Save changes. You need Manage Server to install the bot. [Discord setup](https://docs.discord.com/developers/quick-start/getting-started) · [Gateway interactions](https://docs.discord.com/developers/interactions/overview)
4. Start **RUN-BRISKET-BOT.cmd**. On the Bot tab, generate a token for this new application with **Reset Token**. Paste it only into the masked Connect Brisket Bot window. Resetting an existing token invalidates it. Keep a copy in your password manager for restarts. Never paste it into chat. No application secret, public key, or SmartHQ credentials are required.
5. If needed, use **Open Discord invite**, select your server and approve installation. Choose the server in the local picker and register commands there. This updates that app’s server commands. Use a dedicated application.
6. In a regular text channel your friends can see, type **/setup** and enter the actual cook start in 24-hour time on the smoker PC, for example **05:00**. Use the most recent occurrence in the past 24 hours. Only the app owner can start sharing, finish, or stop. This publishes the dashboard plus automatic milestone and stall messages in that channel.

## During a cook

The shared dashboard shows **Started**, **Elapsed time**, measured temperatures and the recent trend above a graph of the probe and cavity readings. The bot checks for changes every 30 seconds and updates the graph on the same message as new samples arrive. Gaps mark stale or unavailable readings. After **/finish**, the graph stops at the actual pull time and the dashboard shows the final duration and standings.

| Command | Result |
| --- | --- |
| /brisket | Probe, cavity, source times and current trend |
| /graph | Temperature history since the monitor started, with gaps for missing measurements |
| /howlong | Time on the smoker |
| /stall | Possible stall or current rate when enough data exists |
| /guess minutes | One locked guess per person, 1–1440 minutes from now. Your name and time appear on the shared dashboard. |
| /leaderboard | Optional private copy of all predictions or final standings |
| /help | Command guide |
| /setup started | Share this monitor session and its history, or correct its start time |
| /finish confirm:True | Record the pull time now, close guessing and post results. Ties share the win. |
| /stop | Pause sharing without stopping the smoker monitor. Existing messages may remain. Resuming in a different channel clears the guesses. |

The dashboard lists guesses from earliest to latest, with times displayed in each viewer’s time zone. New guesses appear on the next 30-second check without an extra message or mention notification. After **/finish**, the list is sorted by distance from the pull time. Tied winners each get a trophy. Up to 60 guesses appear directly on the card. For larger games, use **All guesses** under the dashboard to page through the complete list privately.

Individual command replies are visible only to the requester. Temperature milestones of 150, 165, 180, 195 and 203°F trigger once per cook when crossed after sharing begins. The monitor needs 30–40 minutes of usable history for trends. Discord shows measured trends and the host’s actual pull time only. Check the source and poll times if a device or PC disconnects. Discord messages cannot refresh while the bot is offline.

## Restart and privacy

- Restart the bot with the same launcher, token and selected server. It resumes an enabled session. Use /stop before closing if you want to prevent automatic resumption. A new monitor CSV needs a fresh /setup. A completed session remains closed.
- The monitor writes local logs, `latest.json` and the HTML dashboard in `data/`. The Discord app reads the readings and session CSV. The bot token and SmartHQ credentials are held in memory. Your browser may retain its own login session.
- Server, channel, message and participant IDs, guesses, clock settings and session progress are stored in `.local/`. Both runtime directories are ignored by Git. Do not share a zip of a used installation. Distribute a fresh clone. Keep credentials out of issues, screenshots, logs and commits.
- Sharing publishes the current log’s graph and readings to everyone with channel access. Guesses are public in that channel. Stopping the bot cannot recall older messages.
- If commands are missing, confirm the chosen server, the install scopes and members’ Use Application Commands permission. Check channel overrides for all four bot permissions. If login fails, use the bot token, not a client secret. Regenerate it if exposed.

## Offline tests

After setup, run the following in PowerShell from the repository root. The tests use synthetic readings and mock Discord interactions. They require no credentials.

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -v
```
