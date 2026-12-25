# Blood Slack

A light, native Slack client for macOS, written in [Blood](https://blood-lang.org/). One process, a
6 MB app, no Electron and no web view.

![A channel with a thread open, on made-up data](docs/screenshot.png)

It is a rewrite of a Rust client built on [GPUI](https://www.gpui.rs), made to find out how Blood
compares on a real app. That Rust client started from
[Nash0x7E2/rust-slack](https://github.com/Nash0x7E2/rust-slack).

> [!WARNING]
> Blood is an early pre-alpha language, and its TLS and cryptography have not been audited. This app
> sends your Slack token over that code. Keep that in mind before using it with a workspace that matters.

## Speed

Measured on an Apple M4 with macOS 27.2, on one real workspace. All apps used the same display, window
size and open conversation.

| | Blood Slack | Rust version | Slack for Mac 4.53 |
|---|---|---|---|
| CPU to launch, window in front | **0.28 s** | 0.56 s | not measured |
| Startup work finished, window in front | **1.1 s** | 2.7 s | not measured |
| CPU to launch, window covered | **0.20 s** | 0.22 s | not measured |
| CPU per scroll step | **3.1 ms** | 5.1 ms | 8.6 ms |
| Memory while scrolling | 128 MB | **112 MB** | 512 MB |
| Memory at rest, window covered | 55–73 MB | **37 MB** | not measured |
| App size | **6 MB** | 15 MB | 273 MB |

Launch numbers are medians of 7 runs, scrolling is the median of 3 runs of 600 wheel events. Memory
counts every process the app starts.

## What it does

- Channels, DMs, group DMs, threads, reactions, edits, uploads and downloads
- Photos, custom emoji, image and link previews, app messages
- Search, mentions, threads, Later, pins, files, bookmarks, canvases (read-only)
- Status, away, do not disturb, scheduled messages, drafts, notifications, Dock badge
- Huddles: shows who is in one; joining opens Slack's huddle page in the browser
- Right-click menus, text selection, file drops, keyboard shortcuts (⌘/ lists them)

Slack's public API does not allow joining a huddle in another app, typing indicators, pressing buttons
in app messages, or reading your starred, muted and custom sidebar sections. Stars and mutes are kept
on your Mac.

## Download

A prebuilt app for Apple silicon is on the
[Releases page](https://github.com/root-daemon/blood-slack/releases/latest). It is not notarized, so
macOS blocks it the first time. After unzipping it into `~/Applications`, clear that flag:

```sh
xattr -dr com.apple.quarantine "$HOME/Applications/Blood Slack.app"
```

Then do steps 1, 2 and 4 below; step 3 is only for building from source.

## Set up

You need macOS 15 or later on Apple silicon. To build from source you also need Xcode's command line
tools and [Blood 0.0.21](https://github.com/anomalyco/blood).

1. Create a Slack app at https://api.slack.com/apps from `slack-app-manifest.json` and install it to
   your workspace. It only gets a user token: there is no bot, and nothing joins a channel. Your
   workspace may ask an admin to approve it.
2. In the app's settings, create an app-level token with the `connections:write` scope.
3. Build and install to `~/Applications`:

   ```sh
   tools/install.sh
   ```

4. Save both tokens in the macOS Keychain, then open the app:

   ```sh
   "$HOME/Applications/Blood Slack.app/Contents/MacOS/blood-slack" --login
   open "$HOME/Applications/Blood Slack.app"
   ```

`--logout` removes the tokens, the saved workspace and the cached pictures of shared files. Run one
copy at a time, because Slack splits live events between connections.

## Your data

- The app talks to Slack directly, as you. There is no server in between and no analytics.
- Tokens are kept in the macOS Keychain and only sent to Slack.
- Names, channels, drafts and settings are kept in `~/Library/Application Support/local.blood-slack`,
  readable only by you. Messages are not saved to disk; profile photos and emoji are cached.
- The Mac's trusted certificates are saved there for up to a day, because reading them at every launch
  is slow. If you stop trusting a certificate, the app can take that long to notice.
- Pictures of files shared in Slack (the previews shown in messages) are cached in
  `~/Library/Caches/local.blood-slack/files`, readable only by you, so scrolling back or opening the app
  again does not download them again. Only the picture is kept, never message text. The oldest go once the
  folder passes 200 MB.

## How it is built

| Part | Files |
|---|---|
| Start-up and the main loop | `main` |
| Slack: requests, live events, files | `api`, `lane`, `backend`, `directory`, `media` |
| Network details | `addresses` (IPv6-only networks), `roots` (certificates) |
| Text: Slack markup, line breaking, selection | `text`, `rich`, `layout`, `textbox`, `select` |
| State and what changes it | `app`, `model`, `store`, `suggest`, `when` |
| Drawing | `views`, `popups` |
| What the toolkit lacks: right clicks, file drops, window place | `native/mac.m` |

Three things did most of the work on speed:

- **One connection.** Start-up makes about fifty requests. They share one HTTP/2 connection and arrive
  together, instead of queueing on several.
- **Fewer frames.** News that arrives in a burst shares one redraw, and nothing is drawn while the
  window is covered.
- **Less per frame.** Only visible rows are built, and long lines are not measured again every time.

## Tests

```sh
blood test
```

To try the window without a real workspace, set `SLACK_API_BASE=http://127.0.0.1:<port>` to a local fake
server. Only loopback addresses are accepted, so a token can never be sent elsewhere by mistake.

## Credits

Emoji names come from [iamcal/emoji-data](https://github.com/iamcal/emoji-data)
([MIT](docs/emoji-data-LICENSE.txt)).

This is an independent project. It is not made, endorsed or supported by Slack Technologies.
