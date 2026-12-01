import { useId, type RefObject } from "react";
import { t } from "../i18n";
import { protectedShareCode } from "../share-code";

export default function ShareCodeField({ value, onChange, disabled, inputRef }: {
  value: string; onChange: (value: string) => void; disabled: boolean; inputRef: RefObject<HTMLInputElement | null>;
}) {
  const help = useId();
  return <>
    <label className="field">{t("Share code")}
      <input type="password" dir="ltr" autoComplete="off" autoCapitalize="none" spellCheck={false}
        required ref={inputRef} value={value} disabled={disabled} aria-describedby={help}
        aria-invalid={value !== "" && !protectedShareCode(value)} onChange={(event) => onChange(event.target.value)} />
    </label>
    <p id={help} className="muted">{t("Enter the sender’s code. Spaces and hyphens are optional. Use 6–256 English letters or digits.")}</p>
  </>;
}
