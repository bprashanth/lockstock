# The Witness · live pilot

Open **Live** in Desktop Code. Ask “What does this app do?” and follow the link. Record something you want to plan. After saving, wait for Dropbox. Try these one at a time.

1. What did we say?
2. How did you choose between those words? From now on, show uncertain names first. Try again.
3. Make the minutes. Compare them with Kavita’s notes.
4. After a follow-up call, ask “What changed?” Check any disagreement against the audio.
5. Build a task board. Check it, then share just the HTML file with a named viewer.

The welcome comparison used [one line](shots/quick.png) and [four activities](shots/activities.png). The latter gives a reason to check the words. The [recorder](shots/start.png) and [narrow view](shots/phone.png) show the next action. [Desktop results](shots/minutes.png) show the short replies and links. All screenshots are from isolated rehearsal runs.

## DGX operator

Run from this directory. The machine needs the sibling buffalOS checkout, its silo-voice environment, GPU weights, ffmpeg, and Claude CLI. WITNESS_HOME is private and outside Dropbox. It holds the existing Stage A config, rclone executable and Dropbox config. Use a fresh destination for each build.

```sh
export WITNESS_HOME="$HOME/lockstock-data/witness-stage-a"
python3 build.py "$WITNESS_HOME/live-kit"
"$WITNESS_HOME/rclone" --config "$WITNESS_HOME/dropbox.conf" copy "$WITNESS_HOME/live-kit" witness:Witness-Room-1/Live --immutable
"$HOME/.local/share/silo-voice/venv/bin/python" -u meeting.py
```

For rehearsal set WITNESS_OUT to an absolute local path ending in /transcripts before starting. The sibling peer folder receives the automated draft. The page says Dropbox even with the local override. To stop the deployed recorder use `systemctl --user stop witness-meeting`. The pilot runs on loopback with no application login. Use only on a trusted machine. Forward port 8885 over SSH. Keep the gateway tunnel to 8879 open too.

Each microphone turn is shared by both readings. The browser captures Kavita’s playback and the server keeps the synthesized original. Whisper and Parakeet independently transcribe the assembled turns. One conversation, two readings. The READY marker follows an rclone check, but the client still needs to finish syncing. Kavita’s separate notes run in the background with a tool-free CLI using the original kit rules. They can take longer or fail independently. No automatic skill edits or public sharing. Audio and text remain in Dropbox. Words leave the machine through the unmasked gateway. Use non-sensitive content and obtain consent.
