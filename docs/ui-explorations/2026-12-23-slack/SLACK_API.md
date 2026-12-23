# What a `chat:write` bot token can do: Slack documentation notes

Researched 2026-12-23, 04:51 to 04:55 UTC. No Slack API was called.

## How far to trust the quotes

`docs.slack.dev`, `api.slack.com` and `slack.com` are blocked by this session's network settings, for the shell and for
WebFetch. **No Slack documentation page was opened.** Every quote carries one of these marks:

- **[repo]**: read directly, verbatim, in a file of Slack's own GitHub repositories. The OpenAPI spec
  (`slack-api-specs`) is old: where a newer source differs, the newer one wins.
- **[search]**: text of the linked Slack page as the web search tool gave it back. The wording is probably Slack's, but
  the tool mixes quotes and paraphrase, so open the link before publishing it as a verbatim quote.
- **[third party]**: not Slack.

"NOT documented" means these searches did not find it, not that the page was read through and lacks it.

Repo sources:

- SPEC: <https://github.com/slackapi/slack-api-specs/blob/master/web-api/slack_web_openapi_v2.json>
- CHAT: <https://github.com/slackapi/node-slack-sdk/blob/main/packages/web-api/src/types/request/chat.ts>
- BLOCKS: <https://github.com/slackapi/node-slack-sdk/blob/main/packages/types/src/block-kit/blocks.ts>
- ELEMENTS: <https://github.com/slackapi/node-slack-sdk/blob/main/packages/types/src/block-kit/block-elements.ts>
- ATTACH: <https://github.com/slackapi/node-slack-sdk/blob/main/packages/types/src/message-attachments.ts>
- TIERS: <https://github.com/slackapi/java-slack-sdk/blob/main/metadata/web-api/rate_limit_tiers.json>

## 1. chat.update

Page: <https://docs.slack.dev/reference/methods/chat.update/>. Guide:
<https://docs.slack.dev/messaging/modifying-messages/>.

- **Scope**: `chat:write`, bot or user token. Documented. [repo SPEC] "Requires scope: `chat:write`"
- **Rate**: Tier 3, 50+ a minute, per method per workspace per app. Documented. [repo TIERS] `"chat.update": "Tier3"`;
  [search] "Tier 3: 50+ per minute"
- **Channel**: an ID. Documented for DMs; a name being refused is implied, not stated. [repo CHAT] "Channel ID for the
  message."; [search] "For direct messages, ensure that this value is a DM ID (starts with D) instead of a User ID
  (starts with either U or W)." An `invalid_channel_id` error exists. Use the `channel` that posting returned.
- **Whose messages**: only its own. Documented. [search] "only messages posted by the authenticated user are able to be
  updated using this method"; "Bot users may also update the messages they post." Ephemeral messages never. An older
  page says a bot must pass `as_user=true`; the current one lists the argument but does not seem to require it.
- **Edit window**: the error is documented; whether the workspace setting binds a bot's own posts is NOT documented:
  needs a live check. [search] `edit_window_closed`: "The message cannot be edited due to the team message edit
  settings." The help page speaks only of "members" and offers any time, never, or within a set time:
  <https://slack.com/help/articles/115004868646-Manage-permissions-for-message-editing-and-deletion>. Assume it can
  bind.
- **Omitted fields**: documented, and the sources disagree by age. Current page [search]: previous blocks are kept only
  if `text` is not provided either; `text` without `blocks` REMOVES the blocks. Old SPEC [repo]: "If you don't include
  this field, the message's previous `blocks` will be retained." Omitted `attachments` are kept; an empty array clears
  them. So always send both `text` and `blocks`, and `attachments: []` to drop a colour bar.
- **"(edited)"**: documented, with two statements. [search] "any message with a bot_id never shows the (edited) label";
  and, "If blocks are used and a message is being updated, the edited flag will not be displayed on the message (the
  flag will be displayed on the message if using text)". Either way a bot's Block Kit card shows none, so the card
  must print its own "updated 14:05".
- **`reply_broadcast`**: documented. [repo CHAT] "Broadcast an existing thread reply to make it visible to everyone in
  the channel or conversation." Error `cant_broadcast_message`. Whether that late broadcast notifies: NOT documented.
- **`username` / icon**: `chat.update` takes no such argument (absent from CHAT's `ChatUpdateArguments`). That the
  original name and icon survive an edit is NOT documented: needs a live check if `chat:write.customize` is used.
- **Type change**: [search] `block_mismatch`: rich-text blocks cannot be swapped for non-rich-text blocks. Its exact
  conditions are unclear; keep a card's block types steady.

| Error | Meaning | Sensible fallback |
| --- | --- | --- |
| `message_not_found` | no message with that `ts` (deleted, or never there) | post a new card, replace the `ts` |
| `cant_update_message` | not this token's message, or not an editable type | post a new card |
| `edit_window_closed` | team message edit settings | post a new card, or reply in its thread |
| `channel_not_found`, `invalid_channel_id` | bad channel value | configuration error, do not retry |
| `is_inactive` | channel frozen, archived or deleted | configuration error, do not retry |
| `external_channel_migrating` | shared channel being migrated | retry later |
| `ratelimited` | read `Retry-After` | wait, then send only the newest state |
| `msg_too_long`, `no_text`, `invalid_blocks`, `block_mismatch` | our payload | plain-text edit, or a new post |
| `missing_scope`, `not_authed`, `invalid_auth`, `token_revoked`, `account_inactive` | the token | stop and say so |

The meanings are from the [search] reading of the page and the [repo] SPEC enum; the fallbacks are advice.

## 2. Does an edit notify anyone?

- **An @mention added by an edit does not notify.** Documented. [search] "Note: If you edit a message and add a
  mention, the person you've mentioned won't be notified. If they aren't already in the channel, you won't see a prompt
  to add them." <https://slack.com/help/articles/205240127-Use-mentions-in-Slack>. It is written about people editing;
  that it holds for `chat.update` is the natural reading, not a statement.
- **An edit in general** (push, unread mark, badge): NOT documented: needs a live check. No page found says that an
  edit notifies, or that it does not.
- **A notification already on the phone when its message is edited or deleted**: NOT documented: needs a live check.

## 3. chat.postMessage

Page: <https://docs.slack.dev/reference/methods/chat.postMessage/>.

- **Thread**: documented. [repo CHAT] "Provide another message's `ts` value to post this message in a thread. Avoid
  using a reply's `ts` value; use its parent's value instead."
- **Broadcast**: documented, default false. [search] "Sparingly, set `reply_broadcast` to `true` if your reply is
  important enough for everyone in the channel to receive." The channel copy is a reference: [search] "it won't contain
  any attachments or message buttons" (<https://docs.slack.dev/tools/python-slack-sdk/web/>).
- **Posting to a user ID**: works with only `chat:write`, documented, **but the page contradicts itself on where it
  lands**. [search] "pass a user's ID (`U123456`) as the value of `channel` to post to that user's App Home channel";
  and also "If the `channel` parameter is set to a User ID (beginning with `U`), the message will appear in that user's
  direct message channel with Slack (the system user, `USLACK`). To post a message to that user's direct message
  channel with the app, use the DM ID (beginning with `D`) instead." Needs a live check: where it appears, and
  whether it can be edited there.
- **Getting the `D…` ID properly** is `conversations.open`, which needs `im:write` (bot token), a scope he may not
  have. Without it, copy the ID from Slack's own interface (from memory: the app's DM, "Copy link", or its details).
- **App setting for a DM**: documented. App settings, App Home, Show Tabs, Messages Tab on; manifest key
  `features.app_home.messages_tab_enabled`. <https://docs.slack.dev/surfaces/app-home/>. `messages_tab_disabled` is
  "Messages tab for the app is disabled." [third party: npm `@microfox/slack` 1.0.5, a copy of the error table]
- **Channel access**: the app must be in the channel. [search] without `chat:write.public` the app must be invited to a
  public channel; a private channel always needs membership. Error `not_in_channel`.
- **Returned**: `channel` and `ts`. Documented. [repo SPEC] example: `"channel": "C1H9RESGL", "ok": true, "ts":
  "1503435956.000247"`. Store both; edit with the returned `channel`, never the configured name or user ID.
- **Idempotency**: NOT documented. `client_msg_id` appears only in two errors, [search] "No duplicate message exists
  associated with `client_msg_id`" and "Channel associated with `client_msg_id` was invalid"; it is no argument in
  Slack's Node or Python SDK. [search] `fatal_error` and `internal_error` may come after part of the operation
  succeeded, so a retry after one, or after a timeout, can post twice.
- **Metadata**: accepted by post and update. [repo CHAT] "Metadata you post to Slack is accessible to any app or user
  who is a member of that workspace." Put nothing private in it, and it cannot be read back without a reading scope.

## 4. Who is notified by what

Pages: <https://slack.com/help/articles/201355156-Configure-your-Slack-notifications>,
<https://slack.com/help/articles/360056534254-Manage-notifications-for-specific-channels-and-direct-messages>,
<https://slack.com/help/articles/115000769927-Use-threads-to-organize-discussions>,
<https://slack.com/help/articles/360025446073-Guide-to-Slack-notifications>.

| Message | "Mentions and direct messages" / "Just mentions" | "Everything" / "All new posts" |
| --- | --- | --- |
| New top-level post, no mention | no (documented by the setting's meaning) | yes (same) |
| Post with `<@U…>` | yes, documented | yes |
| Thread reply, he is not in the thread | no, documented by omission | NOT documented |
| Thread reply, he follows the thread | yes, documented | yes |
| Broadcast reply, no mention | NOT documented | NOT documented; likely as a new post |
| Reply in the app's one-to-one DM | yes, documented | yes |
| DM from the app | yes: DMs notify; nothing found excepts apps | yes |
| An edit | see section 2 | see section 2 |

- **Mentioned means following**: documented. [search] "In channels or DMs with multiple people, you'll be notified of
  new replies if you started the thread, replied to it or were mentioned" (in the original message or any reply). So
  **one mention in a thread makes every later reply in it notify him** until he turns it off for that thread.
- **In a one-to-one DM every thread reply notifies**: documented. [search] "By default, you'll be notified of new
  replies to all threads in one-to-one DMs." Threads do not make a DM quieter.
- **Mentions by an app**: documented. [search] "If the mention is included in an app-published message, the mentioned
  user will also be notified about the reference", only if already a member of the channel.
  <https://docs.slack.dev/messaging/formatting-message-text/>
- **A mention only in `blocks`, not in `text`**: NOT documented whether it notifies. Put it in both.
- **Quiet hours**: a person's own notification schedule pauses everything, mentions included. Documented.
  <https://slack.com/help/articles/214908388-Pause-notifications-with-Do-Not-Disturb>

## 5. chat.delete

Page: <https://docs.slack.dev/reference/methods/chat.delete/>.

- Scope `chat:write`, Tier 3. Documented [repo SPEC, TIERS].
- Own posts only. Documented. [search] "When used with a bot token, this method may delete only messages posted by that
  bot."
- **Parent of a thread**: documented. [search] "If the message has some threaded replies, then those replies will be
  left in the conversation, with a placeholder informing viewers about the deleted message."
  <https://docs.slack.dev/messaging/modifying-messages/>
- Errors [repo SPEC]: `message_not_found`, `channel_not_found`, `cant_delete_message`,
  `compliance_exports_prevent_deletion`.
- Whether the workspace's rule on who may delete binds a bot's own posts: NOT documented: needs a live check.

## 6. Scheduled messages

Pages: <https://docs.slack.dev/reference/methods/chat.scheduleMessage/>,
<https://docs.slack.dev/reference/methods/chat.deleteScheduledMessage/>,
<https://docs.slack.dev/reference/methods/chat.scheduledMessages.list/>.

- Scopes: `chat:write` to schedule and to delete; the list needs none. All Tier 3. Documented [repo SPEC, TIERS]. The
  list returns only what the same token scheduled, and only what is still pending.
- Limits: documented. [search] "You will only be able to schedule a message up to 120 days into the future"
  (`time_too_far`); "You cannot schedule more than 30 messages to post within a 5-minute window to the same channel"
  (`restricted_too_many`).
- **Deleting late**: documented. [search] a scheduled message that has posted, or will post within 60 seconds, cannot be
  deleted; the error is `invalid_scheduled_message_id`.
- **Editing one**: no method for it was found. Delete and schedule again.
- **Its `ts` once posted**: not in the response, which holds `scheduled_message_id` and `post_at` [repo SPEC]; no way
  to learn it without reading was found. So **a scheduled post can probably never be edited or deleted after it posts**.
  A digest that should be edited must be posted by canopy at the time, not scheduled in Slack.

## 7. Link buttons

Page: <https://docs.slack.dev/reference/block-kit/block-elements/button-element/>.

- **A click still sends a payload**: documented. [repo ELEMENTS] "If you're using `url`, you'll still receive an
  interaction payload and will need to send an acknowledgement response."
- **With interactivity off**: the link opens, but Slack shows a warning by the button. The visible warning is NOT
  documented by Slack; users report it consistently. [third party]
  <https://github.com/slackapi/node-slack-sdk/issues/869> ("Warning icon next to button after click"),
  <https://github.com/erikdarlingdata/PerformanceMonitor/issues/6965> ("This app is not configured to handle interactive
  responses", an app with no Request URL). One support article (Gumloop) says no handler is needed, so check once.
- **Alternative**: a link in text, `<https://…|Open the ticket>`, or a `link` element in `rich_text`. Neither is an
  interactive element, so neither sends a payload. A pull request in that PerformanceMonitor project makes this swap.

## 8. Block Kit limits

| Thing | Limit | Source |
| --- | --- | --- |
| Blocks in a message | 50 | [search] <https://docs.slack.dev/reference/block-kit/blocks/> |
| `section` text | 3000 characters | [repo BLOCKS] |
| `section` fields | 10, each 2000 characters, two columns | [repo BLOCKS] |
| `context` elements | 10 | [repo BLOCKS] |
| `header` text | 150 characters, plain text | [repo BLOCKS] |
| `actions` elements | 25 | [repo BLOCKS] |
| Button text / `url` | 75 characters, "may truncate with ~30 characters" / 3000 | [repo ELEMENTS] |
| `markdown` block | 12,000 characters | [repo BLOCKS] |
| `table` | 100 rows of 20 cells | [repo BLOCKS] |
| `card` | title 150, subtitle 150, body 200, subtext 200; 3 buttons ([search]) | [repo BLOCKS] |
| `carousel` | 10 cards | [repo BLOCKS] |
| `container` | 10 child blocks, title 150 | [repo BLOCKS] |
| Top-level `text` | 4,000 advised, cut at 40,000 with `message_truncated` | [search] chat.postMessage page |

- **Newer blocks exist** [repo BLOCKS]: `alert` (`level`: default, info, warning, error, success), `card`, `carousel`,
  `container`, `data_table`, `task_card` (`status`: pending, in_progress, complete, error), `plan` (a list of task
  cards, 50 at most [search]). That each works in an ordinary `chat.postMessage` or `chat.update`, and how it looks on a
  phone, is NOT confirmed: needs a live check. Fall back to `section` and `context` on `invalid_blocks`.
- **"See more"**: documented. [repo BLOCKS] on `section.expand`: "If false or not provided, it may be rendered with a
  'see more' option to expand and show the full text." The length at which it folds is NOT documented.
- **Colour bar**: legacy, not deprecated. [repo ATTACH] "They are not deprecated per se, but they may change in the
  future, in ways that reduce their visibility or utility." `color` takes `good`, `warning`, `danger` or a hex value;
  an attachment may hold `blocks`. Attachment `text` folds at "700+ characters or 5+ line breaks".

## 9. Rate limits

Page: <https://docs.slack.dev/apis/web-api/rate-limits/>.

- Posting: documented. [search] "chat.postMessage generally allows posting one message per second per channel, while
  also maintaining a workspace-wide limit"; short bursts are allowed "but there is no guarantee that messages will be
  stored or displayed to users". Updates, deletes and scheduling: Tier 3, 50+ a minute.
- Over the limit: HTTP 429, error `ratelimited`, with `Retry-After`. Documented.
- **2025-2026 change**: confirmed as far as found: it names only `conversations.history` and `conversations.replies`,
  for apps distributed outside the Marketplace; internal apps keep the old limits. Nothing on posting.
  <https://docs.slack.dev/changelog/2025/05/29/rate-limit-changes-for-non-marketplace-apps/>

## 10. Unfurls

Page: <https://docs.slack.dev/messaging/unfurling-links-in-messages/>.

- Documented, and the wording is confusing: [search] "By default, we unfurl all links in messages posted by users and
  Slack apps", yet text-based pages are said not to unfurl by default for `chat.postMessage` while media does. SPEC
  [repo] fits the second: "Pass true to enable unfurling of primarily text-based content"; "Pass false to disable
  unfurling of media content". Do not rely on the default: send `unfurl_links: false` and `unfurl_media: false`.
- `chat.update` has no `unfurl_*` argument in CHAT. Whether an edit that adds a link unfurls it: NOT documented.
- `http://127.0.0.1/…`: NOT documented. Slack's servers cannot reach it, so no preview is expected (inference). The link
  opens only on the computer canopy runs on, never on his phone.

## 11. What a push notification shows

- **Desktop and phone now differ.** Documented, 13 July 2026: [search] "Slack desktop client notifications now pull text
  from blocks first, falling back to the top-level text field only if no text can be extracted from blocks. Mobile
  notifications continue to exclusively use message.text."
  <https://docs.slack.dev/changelog/2026/07/13/notification-changes/>
- So the first block must read well as a notification too, and `text` must stand alone on the phone.
- Screen readers: [search] "Screen readers will default to the top-level `text` field of your post, and will not read
  the
  content of any interior `blocks`." `text` must hold all that matters.
- Length shown: NOT documented; it depends on the device.
- mrkdwn in a push: NOT documented by Slack. [third party] <https://github.com/ahrefs/monorobot/pull/105> says push
  notifications do not support it. Write `text` as plain words. How `:emoji:` shows: NOT documented; use a real Unicode
  character or none.

## 12. Finding the token's scopes without reading

- Documented. [search] "As you make Web API requests, a x-oauth-scopes HTTP header will be returned with every response
  indicating which scopes the calling token currently has."
  <https://docs.slack.dev/authentication/installing-with-oauth/>
- `auth.test` needs no scope. [repo SPEC] "Requires scope: `none`". So one `auth.test` call prints every scope and posts
  nothing: `curl -sD - -o /dev/null -H "Authorization: Bearer $TOKEN" https://slack.com/api/auth.test`, then look for
  `x-oauth-scopes`. It also returns `bot_id`, `user_id`, `team`.
- `missing_scope` comes with `needed` and `provided`. Documented by example. [search] `"error": "missing_scope",
  "needed": "admin.apps:read", "provided": "read,client,…"`
  <https://docs.slack.dev/reference/methods/admin.apps.requests.list/>

## 13. Incoming webhooks

Page: <https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/>.

- No deleting: documented. [search] "Incoming webhooks do not allow you to delete a message after it's been posted"; use
  `chat.postMessage` instead.
- No `ts`: documented. [search] "the message timestamp is not returned when sending a request to an incoming webhook";
  the
  answer is HTTP 200 with a plain `ok`. So none of the editing designs work with a webhook.
- That editing is impossible follows from having no `ts`; no sentence saying it was found.

## 14. Permalink, pins, bookmarks, canvases, reactions

- `chat.getPermalink`: no scope. Documented. [search] "Bot tokens: No scope required"; hundreds of requests a minute. It
  takes `channel` and `message_ts`. <https://docs.slack.dev/reference/methods/chat.getPermalink/>. **Possible bonus**:
  it returns `message_not_found` [repo SPEC], so it may tell whether a card still exists without a reading scope or an
  edit. Whether it does so for a deleted message is NOT documented: needs a live check.
- `pins.add` / `pins.remove`: `pins:write`. <https://docs.slack.dev/reference/methods/pins.add/>
- `bookmarks.add` / `edit` / `remove`: `bookmarks:write`. <https://api.slack.com/scopes/bookmarks:write>
- `canvases.create` / `edit` / `delete`: `canvases:write`. <https://docs.slack.dev/reference/methods/canvases.delete/>
- `reactions.add` / `remove`: `reactions:write`. <https://docs.slack.dev/reference/scopes/reactions.write/>

All four are writing scopes beyond `chat:write`, so each is a separate request to whoever installs the app.

## 15. Dates

Page: <https://docs.slack.dev/messaging/formatting-message-text/>.

- Documented. [search] `<!date^UNIX_TIMESTAMP^{date_option}^{fallback_text}>`, shown in the reader's own time zone, with
  the fallback used when a client cannot render it. **The search tool garbled the separator**: from memory it is
  `<!date^1392734382^{date_short_pretty} at {time}^https://optional.link|fallback text>`, with a pipe before the
  fallback; check the page. In `rich_text`, the `date` element is exact [repo ELEMENTS]: `timestamp`, `format`,
  optional `url` and `fallback`, with tokens such as `{date_short_pretty}`, `{time}` and `{ago}`.
- In a push notification: NOT documented. Write the time as plain words in `text`, and use the date token only in
  blocks.

## Live checks worth running (in a private test channel, two minutes)

1. `auth.test`: read `x-oauth-scopes`.
2. Post a Block Kit card; keep `channel` and `ts`; edit it: does it change, notify, or mark the channel unread?
3. Edit it again adding `<@me>`: silent, as the help centre says?
4. Reply in its thread with `<@me>`, then reply without: does the second one notify?
5. Reply with `reply_broadcast`, no mention: does it notify?
6. Click a link button: is there a warning?
7. Edit a card a day or more old: `edit_window_closed`?
8. Delete a card by hand in Slack, then edit it, and ask `chat.getPermalink` for it: `message_not_found` from both?
9. Only if DMs matter: post to his own `U…` ID. Does it come from the app or from "Slack", and can it be edited?

## Left undone

- Opening the Slack pages themselves, which needs `docs.slack.dev`, `api.slack.com` and `slack.com` allowed in the
  environment's network settings. Every [search] quote should be checked there before it is published as verbatim.
