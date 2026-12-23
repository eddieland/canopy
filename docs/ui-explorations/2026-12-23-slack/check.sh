#!/usr/bin/env bash
# Whether your Slack token can edit its own posts, and which posts reach your phone: two minutes, in a channel of yours.
#
#   ./check.sh C0123ABCD U0123ABCD
#
# The channel's id, then your own member id. It posts one message and one reply, edits the message twice, schedules a
# post and takes it back, and deletes what it posted. It reads nothing from Slack. The token is read from the sink's
# file, and is on no command line.
set -euo pipefail

channel=${1:?the id of a channel the app is in, such as C0123ABCD}
me=${2:?your own member id, such as U0123ABCD}
token_file=${SLACK_TOKEN_FILE:-${XDG_CONFIG_HOME:-$HOME/.config}/canopy/slack-token}
api=${SLACK_API:-https://slack.com/api}
wait=${CHECK_WAIT:-15}

call() { # method, JSON body
  curl -sS -H @<(printf 'Authorization: Bearer %s' "$(<"$token_file")") \
    -H 'Content-Type: application/json; charset=utf-8' "$api/$1" --data "$2"
}
field() { sed -nE "s/.*\"$1\": *\"([^\"]+)\".*/\1/p" <<<"$2" | head -n 1; }
said() { # what was tried, Slack's reply
  if grep -qE '"ok": *true' <<<"$2"; then echo "yes  $1"; else echo "NO   $1: $(field error "$2")"; fi
}
section() { printf '[{"type":"section","text":{"type":"mrkdwn","text":"%s"}}]' "$1"; }

echo "The token's scopes:"
curl -sS -D - -o /dev/null -H @<(printf 'Authorization: Bearer %s' "$(<"$token_file")") "$api/auth.test" |
  grep -i '^x-oauth-scopes' || echo "  Slack named none"
echo

reply=$(call chat.postMessage "{\"channel\":\"$channel\",\"text\":\"canopy check: posted\",\"blocks\":$(section "canopy check: posted")}")
said "post" "$reply"
ts=$(field ts "$reply")
id=$(field channel "$reply")
[[ -n $ts ]] || exit 1
echo "     Look at the phone: did that notify you? It should only if the channel is on All new posts."
sleep "$wait"

text="canopy check: edited"
said "edit" "$(call chat.update "{\"channel\":\"$id\",\"ts\":\"$ts\",\"text\":\"$text\",\"blocks\":$(section "$text")}")"
echo "     The message should have changed where it stands, with nothing on the phone and the channel not bold again."
sleep "$wait"

text="canopy check: edited to name <@$me>"
said "edit that names you" "$(call chat.update "{\"channel\":\"$id\",\"ts\":\"$ts\",\"text\":\"$text\",\"blocks\":$(section "$text")}")"
echo "     Still nothing on the phone, by Slack's help pages."
sleep "$wait"

text="canopy check: a reply that names <@$me>"
reply=$(call chat.postMessage "{\"channel\":\"$id\",\"thread_ts\":\"$ts\",\"text\":\"$text\",\"blocks\":$(section "$text")}")
said "reply that names you" "$reply"
under=$(field ts "$reply")
echo "     This one should be on the phone."
sleep "$wait"

at=$(($(date +%s) + 600))
reply=$(call chat.scheduleMessage "{\"channel\":\"$id\",\"thread_ts\":\"$ts\",\"post_at\":$at,\"text\":\"canopy check: too late\"}")
said "schedule a reply" "$reply"
name=$(field scheduled_message_id "$reply")
said "take it back" "$(call chat.deleteScheduledMessage "{\"channel\":\"$id\",\"scheduled_message_id\":\"$name\"}")"

[[ -z $under ]] || said "delete the reply" "$(call chat.delete "{\"channel\":\"$id\",\"ts\":\"$under\"}")"
said "delete the post" "$(call chat.delete "{\"channel\":\"$id\",\"ts\":\"$ts\"}")"
