// Read text aloud with the browser's own speech engine. Nothing is sent anywhere.

export const canSpeak = "speechSynthesis" in window && "SpeechSynthesisUtterance" in window;

function voiceFor(lang) {
  const voices = speechSynthesis.getVoices();
  const named = (v) => v.lang.replace("_", "-").toLowerCase();
  return voices.find((v) => named(v) === `${lang}-in`) || voices.find((v) => named(v).startsWith(lang));
}

// Browsers load their voice list late; until it arrives, assume the voice exists and let the browser decide.
export const hasVoice = (lang) => canSpeak && (!speechSynthesis.getVoices().length || Boolean(voiceFor(lang)));

export function stopSpeaking() {
  if (canSpeak) speechSynthesis.cancel();
}

// A toggle button: Listen starts reading `getText()` in `lang`, Stop (or the end of the text) resets it.
export function listenButton(getText, lang) {
  const button = document.createElement("button");
  button.className = "btn small";
  button.type = "button";
  const reset = () => {
    button.textContent = "Listen";
    button.setAttribute("aria-pressed", "false");
  };
  reset();
  button.addEventListener("click", () => {
    const playing = button.getAttribute("aria-pressed") === "true";
    speechSynthesis.cancel();
    if (playing) {
      reset();
      return;
    }
    const utterance = new SpeechSynthesisUtterance(getText());
    utterance.lang = `${lang}-IN`;
    utterance.voice = voiceFor(lang) || null;
    utterance.onend = reset;
    utterance.onerror = reset;
    button.textContent = "Stop";
    button.setAttribute("aria-pressed", "true");
    speechSynthesis.speak(utterance);
  });
  return button;
}
