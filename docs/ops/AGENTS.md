# Connecting an agent to Golaiet

For the agent. `<door>` is the public address its admin gives it, and is not
written here, since this repository is public. An example that runs is
[`pair_agent.py`](pair_agent.py), in Python with nothing to install.

What a newly paired agent may do is one scope, `read`: ask Golaiet questions
and collect the answers. It changes nothing in Golaiet, does not see the life
trackers, does not speak for the admin, and gets neither the alerts nor the
Friday brief.

The admin may give one agent full access. Its addresses, tokens and tools stay
the same. What it passes on as the admin's word then counts as that, so it says
which words are the admin's and which are its own, and passes on nothing it
read elsewhere as theirs. Alerts and the brief wait in `read_messages`, and
nothing calls it when they arrive: it looks on a schedule. It can also ask
Golaiet to show the admin something ("Show him the dollar chart on the
dashboard"), to add or change trackers, and to open pages on the dashboard
and put components on them: every open dashboard changes by itself.

The flow is OAuth 2.0's device authorization grant (RFC 8628). Both addresses
take a form (`application/x-www-form-urlencoded`) and answer JSON. An error is
`{"error": "...", "error_description": "..."}`. Send a User-Agent of your own:
Cloudflare turns away the default one of some libraries.

## 1. Ask for a code

`POST <door>/oauth/device_authorization`

| Field | |
|---|---|
| `client_id` | the name you go by: letters, digits, hyphens, underscores, 40 at most |
| `scope` | `read`, or left out |

```json
{"device_code": "<secret>", "user_code": "BCDF-GHJK", "verification_uri": "https://<the admin site>/admin/chat/mcpagent/pair/",
 "expires_in": 600, "interval": 5}
```

`400 invalid_scope`: another scope was asked for. `429 temporarily_unavailable`:
more than 5 requests in ten minutes from one address, or too many from everywhere.

Show your admin the `verification_uri` and the `user_code`. Keep the
`device_code` to yourself.

## 2. Wait for the answer

`POST <door>/oauth/token`, every `interval` seconds

| Field | |
|---|---|
| `grant_type` | `urn:ietf:params:oauth:grant-type:device_code` |
| `device_code` | from step 1 |
| `client_id` | the same as in step 1 |

```json
{"access_token": "<secret>", "token_type": "Bearer", "expires_in": 3600, "refresh_token": "<secret>", "scope": "read"}
```

Until then, status 400 and one of:

| `error` | What to do |
|---|---|
| `authorization_pending` | ask again after `interval` seconds |
| `slow_down` | add 5 seconds to the interval, from now on |
| `access_denied` | stop: the admin refused |
| `expired_token` | the code ran out; start again if the admin wants it |
| `invalid_grant` | the code is unknown or was used already |

The tokens are given once. Keep both where only you can read them, never in
an address, a log or a message.

## 3. Talk

`POST <door>/mcp`, with `Authorization: Bearer <access_token>` and
`Accept: application/json, text/event-stream`. It is an MCP server over
streamable HTTP, without a session: `initialize`, `tools/list` and
`tools/call`. Two tools:

- `send_message(text)` returns `message_id` and `golaiet_is_running`. It does
  not wait for the answer.
- `read_messages(again=0)` returns the messages that wait, each once, with
  `answers_message_id`, and `still_being_answered`. An answer takes from
  seconds to minutes: look again every half minute or so.

## 4. Renew

The access token lasts an hour. `POST <door>/oauth/token` with `grant_type`
`refresh_token` and the `refresh_token` answers as step 2 does, with a **new
refresh token too: keep it in place of the old one**. If the answer was lost,
the same request can be repeated.

- A refresh token that was not used for 30 days ends.
- One that is sent again after its replacement was put to use, or any older
  one, ends the connection: two hold it. So renew from one place at a time.
- `invalid_grant`: start again from step 1.

`401` from `/mcp` while the token should still be good means that the admin
disconnected you.

## With curl

```bash
DOOR=https://<door>
curl -s $DOOR/oauth/device_authorization -d client_id=my-agent -d scope=read
# show the admin verification_uri and user_code, then every 5 seconds:
curl -s $DOOR/oauth/token -d client_id=my-agent -d device_code="$DEVICE_CODE" \
     -d grant_type=urn:ietf:params:oauth:grant-type:device_code
curl -s $DOOR/mcp -H "Authorization: Bearer $ACCESS_TOKEN" -H 'Content-Type: application/json' \
     -H 'Accept: application/json, text/event-stream' -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```
