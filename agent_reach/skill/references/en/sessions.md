# Sessions and the dedicated browser

Read this when the user wants to log in, log out or switch accounts, or when a result returns `NEED_LOGIN`.

## Dedicated browser

- All browser channels share one dedicated browser profile, separate from the user's everyday Chrome; the program never closes or changes the user's everyday browser.
- The engine is CloakBrowser first; if download or install fails it uses the Chrome installed on this machine and remembers that fallback instead of downloading again every time. After the network is fixed, `agent-reach browser setup --retry-cloak` tries again.
- `agent-reach add <channel>` prepares Node, OpenCLI, the engine and the extension automatically. Tools are installed at the versions this release tested. On Windows with the Chrome fallback, the user may need to click "Add to Chrome" once.
- Headless by default, with no window. Only `agent-reach login <channel>` shows a window; while it is open, queries use that window and do not close it, and while the user is logging in, wait for them to say they are done before querying. After the window closes, later queries go back to headless.
- It closes after 10 minutes idle and reopens on the next call; real page actions and Reach calls reset the timer. During login it saves regularly, so the user does not need to close the window.
- Parallel use: at most 2 at once on the same platform and 4 across all platforms; extra calls queue for up to 2 minutes and return `BUSY` only if they cannot start. Two searches on the same platform are at least 10 seconds apart. Opening a login window, logging out and reinstalling the browser wait for running queries to finish.
- `agent-reach browser status` shows the state, `browser setup` prepares the engine and extension, and `browser stop` closes the browser the program manages.

## Reusing an existing login automatically

1. The first time a site is used, if the user's Chrome is connected to the OpenCLI extension, the program copies that site's login (that site's cookies only) into the dedicated browser once. It does not copy the whole browser folder, other sites or the password store, and it does not change the source browser.
2. After a successful copy, the saved session is reused from then on and is not copied again on a schedule. A cookie being present does not mean the login is valid; the result of a real action decides.
3. When the user's Chrome is not connected to the extension, do not promise automatic reuse, and do not conclude from it that the user is not logged in; use the session Reach has saved.
4. When several browsers on this machine are logged in to the site: `agent-reach browser profiles` lists the sources and `agent-reach browser use <ID>` picks one; it never switches at random.
5. `agent-reach login <channel> --import-existing` copies that site's login again on demand, without opening a window. If no login can be copied, or the OpenCLI Bridge is not running, it returns `NEED_SETUP` and the saved session is unchanged.
6. Once the user has logged in themselves in the dedicated window, or has run `logout` / `remove`, logins are no longer copied automatically, so a logged-out session does not come back.

## When the user must log in themselves

- Ask the user to log in only when a result actually returns `NEED_LOGIN` and the rest of the task really needs that path. A login button next to the content does not count as requiring login.
- `agent-reach login <channel>` opens the dedicated browser at the site's login page and the user logs in themselves. You do not log in for them, ask for passwords or output cookies.
- If the result's `next` lists follow-up steps, follow them; some native-tool channels (such as Xueqiu) need `agent-reach login <channel> --sync` after login.
- When the user is done, run the original action again to verify.

## Platform differences

- BOSS Zhipin on-site search goes through OpenCLI and shares the dedicated browser. If a job detail asks for login because of an upstream false report, do not make the user log in again and again.
- Bilibili hands the existing login to Bilibili's official command-line tool only when reading subtitles; plain search does not prepare a browser.
- Xueqiu community actions need login; the session expires within a few hours, after which repeat the login steps.

## Logging out and removing

- `agent-reach logout <channel>`: clears that site's login in the dedicated browser and the channel's own state; other sites stay.
- `agent-reach remove <channel>`: removes the channel and also clears that site's login and storage; other sites stay. If cleanup fails, the channel record stays and an error is returned, so the user can try again.
- After either one, that site's login is no longer copied automatically.
