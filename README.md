# LinkSwitch

[![Latest release](https://img.shields.io/github/v/release/ebrahimhaghighat77/LinkSwitch)](https://github.com/ebrahimhaghighat77/LinkSwitch/releases/latest) [![Downloads](https://img.shields.io/github/downloads/ebrahimhaghighat77/LinkSwitch/total)](https://github.com/ebrahimhaghighat77/LinkSwitch/releases)

LinkSwitch shows the live quality of every internet connection on a Windows PC, points out the best one for gaming and switches Windows to it in one click. It is built for setups with several modems at once: Ethernet, USB tethering and Wi-Fi side by side.

## What it does

- **Live quality for every connection.** Each connected adapter is measured in parallel, 4 times a second, with UDP queries sent from that adapter only. Cards show ping, jitter, packet loss, the worst 5% and a 30-second graph where lost packets show as red bars. First results appear in about 5 seconds.
- **Best for gaming.** The connection with the lowest combined ping, jitter and loss gets a green badge.
- **One-click switching.** "Use this" makes that connection the Windows default route and pushes the others back. A turned-off adapter is turned on first. LinkSwitch asks for administrator rights once when it opens, so switching needs no further prompts.
- **Downloads on another connection.** A built-in proxy on `127.0.0.1:1080` (HTTP and SOCKS5 on the same port) sends traffic out through the connection you pick, so a download manager can use one modem while your game uses another.
- **Other saved Wi-Fi networks** in range can be joined from the app.
- **Updates.** About → Check for updates finds a newer release here and installs it.

UDP is used instead of ping because some mobile operators rate-limit ICMP, which makes plain ping report loss that games never see.

## Install

Download `LinkSwitch-Setup-<version>.exe` from [Releases](https://github.com/ebrahimhaghighat77/LinkSwitch/releases) and run it. It installs for the current user and adds a desktop shortcut.

## Sending downloads through another connection

1. In LinkSwitch, under **Downloads**, pick the connection downloads should use.
2. In your download manager, set a manual **HTTP** or **SOCKS5** proxy: host `127.0.0.1`, port `1080`. The **Setup guide** in the Downloads section (open until the proxy carries its first download) detects AB Download Manager, Internet Download Manager and Free Download Manager and shows the steps for the ones installed.

Only apps set to use the proxy go through it. The proxy runs while LinkSwitch is open. If the chosen connection drops, downloads pause and retry instead of moving to the game's connection.

## Build from source

Requires Windows, Python 3.13 with `pywebview` and `pyinstaller`, and NSIS (`makensis`).

```powershell
.\build.ps1
```

The installer is written to `dist\LinkSwitch-Setup-<version>.exe`. Releases must be tagged `v<version>` with that file attached, or the in-app updater won't find them.

## Buy me a coffee

If LinkSwitch helped you, you can say thanks with a coffee in USDT, Litecoin or Bitcoin. No account needed.

<a href="https://scidev.dev/coffee/"><img src="https://raw.githubusercontent.com/SciDev-Team/Sci-Rescue/main/assets/buy-me-a-coffee.png" width="201" alt="Buy me a coffee"></a>

## Credits

Made by [Ebrahim](https://github.com/ebrahimhaghighat77) and the [SciDev Team](https://github.com/SciDev-Team) · [scidev.ir](https://scidev.ir/)

MIT License.
