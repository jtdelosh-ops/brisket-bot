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
6. In a regular text channel your friends can see, type **/setup** and enter the actual cook start in 24-hour time on the smoker PC, for example **05:00**. Use the most recent occurrence in the past 24 hours. Only the app owner can manage the cook. This publishes the dashboard plus automatic milestone and stall messages in that channel.

## Windows desktop and tray

Run **CREATE-DESKTOP-SHORTCUT.cmd** once. The **Brisket Bot** desktop shortcut opens a launcher with three independent choices. Closing the launcher leaves the tools you opened running.

- **Brisket Bot** opens the masked Discord sign-in. Pick your server. The tray icon appears once the commands are registered. Look in the hidden icons menu by the clock if needed.
- **Smoker monitor** opens SmartHQ sign-in and a console for device selection. Keep the console open while logging. Use Ctrl+C there to stop collection. This button and **RUN-MONITOR.cmd** share a single-instance lock. Let any older monitor finish before switching versions.
- **Cook clock** opens the local elapsed timer. It can run independently of Discord.

Right-click the tray icon for connection status, both dashboards and these controls. Double-click the icon to jump to the shared Discord message.

| Control | Effect |
| --- | --- |
| Open Discord dashboard | Opens the current shared message in your browser. Use **/setup** first if sharing is paused. |
| Open local dashboard | Opens the monitor’s local HTML page. Check the timestamps if the monitor has stopped. |
| Restart bot | Confirms, disconnects and creates a fresh Discord client using the same in-memory sign-in and server. The bot reloads saved cook data. To load newly installed code, shut down and relaunch instead. |
| Manage saved token | Confirm saving the current authenticated token or forgetting its Windows copy. Neither action changes the active connection. To change bot accounts, shut down and sign in again. |
| Shut down bot | Confirms, lets the current cook update finish, removes the tray icon and disconnects. |

The app owner can also run **/shutdown** in the selected Discord server, even without an active dashboard. Choose **Shut down bot** or **Cancel** in the private prompt within 45 seconds. Closing the prompt or letting it expire leaves the bot running.

**/stop** pauses sharing while the bot stays online. **/shutdown** leaves the dashboard and saved cook in place. A previously enabled session resumes at the next login. Dashboard updates and reminders stop while offline. Both commands leave the smoker, monitor and clock alone. You need local access to start the bot again.

## Remember your Discord bot token on Windows

1. Run **RUN-BRISKET-BOT.cmd**. Paste the Discord bot token into the masked field. Leave **Remember token** unchecked for a one-time login.
2. To save it for this installation, select **Remember token in Windows Credential Manager**, then **Connect with entered token**. After Discord accepts the token, the server picker confirms whether Windows saved it. Check the notice before selecting a server. Canceling server selection does not undo a save.
3. Next time, click **Connect with saved token** and select the server. The launcher reads the saved value only when you click that button. It never fills the text box with it.
4. To replace a saved token, enter a new one and check **Remember token** again. A rejected login leaves the old entry unchanged. To remove it, click **Forget token** and confirm. This removes the Windows copy only. If a token was exposed, reset it in the Discord Developer Portal.

The saved credential is local to this Windows user and computer. Other programs running as that user can access it. Save only on a trusted Windows account. Each installation uses its folder path as part of the Windows generic credential name, beginning with **BrisketBot:Discord:**. Before moving or removing the folder, forget its token or remove that entry in Windows Credential Manager. An unchecked login leaves any previous entry in place. Keep your own secure backup.

If storage support is unavailable, the launcher still accepts a token for the current session. No fallback file is written. SmartHQ sign-in is unchanged.

If upgrading an existing checkout, run **SETUP.cmd** once to install Windows credential support.

## From first smoke to the reveal

After updating, restart **RUN-BRISKET-BOT.cmd** and register the commands on the same server. Existing cooks keep their guesses and recorded pull time. For a previously finished cook, use **/details** and **/reveal** before starting another log. Enter the actual rest in minutes if known. Missing rest times stay unrecorded.

| Stage | Host action | What friends see |
| --- | --- | --- |
| Smoking | **/setup** with the start time, then **/details** | Measured temperatures, elapsed time, graph, prep notes and locked guesses |
| Checking tenderness | **/check** and select a button | Latest check with its time and next reminder |
| Resting | **/finish** with confirmation, or confirm a tender check | Pull time and temperature, fixed cook duration, running rest timer, final graph and winners |
| The reveal | **/reveal** with optional photos and verdict | Finished recap on the same dashboard and five star buttons |

### Host controls

- **/setup** defaults to brisket. Pork shoulder, ribs, chicken and Other are available on first setup. Those profiles skip brisket milestones. Set **check_at** for one custom temperature reminder in °F. These options affect the Discord bot only. The standalone monitor retains its own alert settings.
- **/details** accepts a name, cut, weight including units, wood, wrap and notes. For example, enter “Sunday smoke”, “Point”, “5 lb”, “Oak” and “Foil with tallow”. Edit individual fields or enter a dash to clear one. Everything entered here is public in this channel.
- **/check** opens private buttons. **Still firm** schedules a 20-minute reminder. **Almost there** schedules 10 minutes. **Probe tender** cancels the reminder and offers a separate pull confirmation. Each new selection replaces the previous reminder. The bot saves the check time, result and fresh probe reading when available. A reminder survives restart and fires on the next available check if overdue. Pulling or pausing cancels it.
- **/finish** records the pull now. Enter **final_f** to supply a measured temperature manually. The bot otherwise takes a fresh reading from this cook. Missing readings stay unrecorded. It announces winners once and keeps the rest timer on the dashboard. The matching local clock follows along.
- **/reveal** ends the rest and opens voting. Optional **whole** and **sliced** uploads are public. Add a **verdict**, or enter **rest_minutes** and **final_f** to correct the recap. Run it again to replace a photo or add the second one. The first rest duration stays fixed unless explicitly corrected. Upload still JPEG, PNG or WebP images up to 8 MiB and 25 megapixels each. The bot re-encodes them without metadata. The original uploads also go to Discord.
- **/stop** pauses sharing. To resume a paused, finished cook, run **/setup** with no arguments in its original channel, even with the monitor offline. Pull time and guesses stay locked. Earlier messages and attachments can remain visible. Switching channels on a paused active cook clears guesses, checks and prep notes. A new monitor log needs a fresh **/setup**. Finish and reveal the previous cook first to capture it in full. Starting another log retires the previous dashboard controls.

### Community and history

| Command or control | Result |
| --- | --- |
| /brisket · /graph | Current card or measured temperature graph |
| /howlong · /stall | Time on the smoker or recent trend |
| /guess minutes | One public, locked guess per person, 1–1440 minutes from now |
| /leaderboard | Private list of all guesses or final results. Tied closest guesses all win. |
| 1–5 ★ | Rate the current reveal. Choose again to replace your vote. Only the average and count appear publicly. |
| /history | Completed cooks in this channel, newest first. Use **number** for a recap, photos, graph and check log. |
| /compare | Select a historical **number** to compare against the current cook. Set **against** to compare two historical numbers. Curves align by time since each cook began. |
| /alltime | Rank guessers by wins and then smallest error across completed cooks in this channel. |
| /badges | Earn Sharpshooter within 60 seconds, Closest guess for a win, Repeat champion for two wins and Regular for three entries. |
| /help | Private command guide |

Command replies are private. Published dashboard changes, game results and alerts appear in the shared channel. The bot checks every 30 seconds. Brisket milestones at 150, 165, 180, 195 and 203°F trigger once when crossed after sharing starts. Only 195°F, 203°F, a custom check temperature and scheduled check reminders mention the app owner. Routine edits and stall messages are quiet. Discord notification preferences still apply.

The dashboard lists up to 60 guesses in time order, then by distance from the pull when finished. **All guesses** pages through larger fields. Use **page** for older history, longer check logs or all-time standings. The monitor needs 30–40 minutes of usable readings for trends. Gaps in the graph indicate missing readings. Discord shows no predicted finish. Keep the bot connected to receive updates.

The journal is scoped to the selected server and shared channel. A cook enters history at pull time. Records include samples through the pull, prep and tasting notes, checks, guesses, ratings, user IDs and photo copies. Back up the private state folder together with the logs. Replaced photos may remain in backups or earlier Discord messages. Never commit private state or cook photos to a public repository.

## Restart and privacy

- Restart the bot with the same launcher, token and selected server. It resumes an enabled session. Use /stop before closing if you want to prevent automatic resumption. A new monitor CSV needs a fresh /setup. A finished cook remains closed to guesses.
- The monitor writes local logs, `latest.json` and the HTML dashboard in `data/`. The Discord app reads the readings and session CSV. Only the Discord token can be saved, with your consent, in Windows Credential Manager. SmartHQ credentials stay in memory. Your browser may retain its own login session.
- Server, channel, message and participant IDs, guesses, clock settings and session progress are stored in `.local/`. Both runtime directories are ignored by Git. Do not share a zip of a used installation. Distribute a fresh clone. Keep credentials out of issues, screenshots, logs and commits.
- Sharing publishes the current log’s graph and readings to everyone with channel access. Guesses are public in that channel. Stopping the bot cannot recall older messages.
- If commands are missing, confirm the chosen server, the install scopes and members’ Use Application Commands permission. Check channel overrides for all four bot permissions. If login fails, use the bot token, not a client secret. Regenerate it if exposed.

## Offline tests

After setup, run the following in PowerShell from the repository root. The tests use synthetic readings and mock Discord interactions. They require no credentials.

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -v
```
