# OpenAI voice design notes

This is the original implementation plan. For current setup, supported controls
and fallback behavior, see [Change the voice](README.md#change-the-voice).

## Desired first experience

Open the existing dashboard at http://localhost:8766, go to Settings → Voice, select a voice, and click Preview. Compare voices with the same short sentence. Click Save to use the chosen voice for Rocky's next reply. Reopening the dashboard or restarting the brain should show the saved choice. Make this available for built-in Rocky without creating a custom personality.

Use [OpenAI.fm](https://www.openai.fm/) as an audition reference. Generate previews and live speech through the official API. Offer the voices supported by the selected API model. The [Realtime guide](https://developers.openai.com/api/docs/guides/realtime-conversations) currently lists Cedar, Marin, Alloy, Ash, Ballad, Coral, Echo, Sage, Shimmer and Verse. Suggest Cedar first and Marin second. Keep Microsoft David active until the user saves an OpenAI voice. Include a Windows default option to switch back.

## 1. Prove the voice path first

- Check the installed Python SDK and current model access. Use the existing server-side OPENAI_API_KEY and the official Realtime WebSocket endpoint with gpt-realtime-2.1-mini. The [OpenAI speech guide](https://developers.openai.com/api/docs/guides/text-to-speech) lists January 6, 2027 as the retirement date for the older speech models. Recheck before implementation.
- Build one shared provider in server/brain/openai_voice.py for previews and normal speech. Pass only the cleaned sentence to an isolated, text-input, audio-output response with tools and turn detection disabled. Give explicit instructions to read the provided text verbatim, including questions, without answering it. Use a fresh session for a different voice. Keep requests independent of earlier sentences. Keep the key and all provider calls server-side.
- Realtime can paraphrase. Before enabling live playback, listen to Cedar and Marin, inspect output transcripts and compare against the supplied text. Include “Good morning”, “The bedroom is 21.2 degrees Celsius”, “About 22 minutes left on your print”, and “Should I turn off the lights?” Check numbers, units, names, omitted words, and extra answers. If accuracy fails, keep David active and report the discrepancy. For factual readings, buffer and verify the transcript before playback, allowing equivalent spoken numbers and units. Fall back on missing or inconsistent results.
- Convert 24 kHz mono signed 16-bit PCM to Rocky's 16 kHz mono signed 16-bit little-endian PCM. Use a stateful, band-limited resampler across chunks, handle partial samples and flush once. Feed Rocky's existing Leveler once. Test duration, clipping and intelligibility.

## 2. Add the picker and preview

- In server/brain/settings.py, add a validated saved choice under the existing settings schema. Use a single server-side catalog for IDs and labels. Keep the trial selection separate from the active voice. Bind the voice once per reply so changing it mid-sentence takes effect next turn.
- In server/brain/dashboard.html, add the dropdown, Preview/Stop, Save, active voice and a concise error message. Label OpenAI voices as AI-generated and note that previews use API credits. Start with one shared line such as “Good morning. It's great to be back at the desk with you.” Generate only on click. Cancel stale previews, prevent overlap with live replies and keep previews out of conversation history and spoken-word counts.
- Adapt the protected preview handler in server/launcher.py and the existing sample path in server/brain/characters.py. Respect the dashboard's localhost, origin and X-Rocky-Console checks. Use Rocky's selected Realtek output for previews on this PC. Browser audio may default to the HyperX headset. Surface preview failures explicitly so users know which voice they heard. Saving should apply without a restart via the existing settings reload mechanism in server/brain/main.py.

## 3. Replace Fish Audio throughout

- Trace server/brain/mouth.py stream(), server/brain/main.py SpokenReply and say(). Route normal chat, Home Assistant answers, printer estimates and office greetings through the selected voice. Preserve Luna for reasoning, local speech recognition, quote cleanup, cancellation, mouth animation, mic muting, Realtek device refresh and the ESP32 playback path. Preserve the goodnight greeting before monitor shutdown and morning greeting after wake.
- Remove active Fish network calls, Fish-only controls, pricing text, prompt directions and credentials requirements. Review config.py, characters.py, personality.py, thinking.py, dashboard.html, launcher.py, .env.example and README.md. Existing character files with Fish IDs and acting models must still load and retain names, prompts and wake words. Use the global voice for all personalities in this first release. Leave private .env keys and original character files intact.
- Set bounded connection and response timeouts. Close streams on cancellation or shutdown. On missing key, quota, network or audio failure before playback, use the existing Windows voice and show the reason. Never replay a sentence that has already started or answer twice. Avoid retrying every sentence during an outage. Keep credentials, raw audio and transcript contents out of new diagnostic logs.

## 4. Verify and deliver

- Add focused tests for settings persistence and invalid IDs, legacy characters, preview isolation, provider errors, cancellation, audio conversion and fallback. Run the existing suite from server using .venv\Scripts\python.exe -m pytest -q. Respect the current working tree, which includes local Rocky integrations.
- Test the built-in Rocky dashboard using two distinct voices. Verify Preview leaves the active selection alone, Save changes the next reply, and the choice survives restart. Test a read-only Home Assistant query and simulate both office routines with monitor and lighting actions mocked. Confirm MQTT, microphone and robot reconnect. Verify David remains selectable. Record time to first audio and any accuracy issues.
- Report the selected voice, what was heard and verified, any fallback, and how to switch back. Keep firmware, Home Assistant automations and MQTT schemas outside this change. Defer style presets, voice cloning and new billing sensors until requested.

## References

- [OpenAI Realtime model](https://developers.openai.com/api/docs/models/gpt-realtime-2.1-mini)
- [Realtime conversations and voice settings](https://developers.openai.com/api/docs/guides/realtime-conversations)
- [Speech API migration notice](https://developers.openai.com/api/docs/guides/text-to-speech)
