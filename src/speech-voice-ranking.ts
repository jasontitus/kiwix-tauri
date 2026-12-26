import type { InstalledVoice } from "./speech-preferences";

export interface RankedSpeechVoice {
  voice: InstalledVoice;
  desired: boolean;
}

/** iOS lists the robotic Eloquence voices with the same quality as its usual ones. */
const robotic = (voice: InstalledVoice) => voice.voiceURI.startsWith("com.apple.eloquence.");

/** Exact language first, then native quality, natural voices, system default, and name. */
export function rankMatchingVoices(matching: RankedSpeechVoice[]): InstalledVoice[] {
  return matching
    .sort((a, b) =>
      Number(b.desired) - Number(a.desired) ||
      (b.voice.quality ?? 0) - (a.voice.quality ?? 0) ||
      Number(robotic(a.voice)) - Number(robotic(b.voice)) ||
      Number(b.voice.default) - Number(a.voice.default) ||
      a.voice.name.localeCompare(b.voice.name))
    .map((entry) => entry.voice);
}
