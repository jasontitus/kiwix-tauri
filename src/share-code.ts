/** LocalSwarm §4.1: validate ASCII before case folding; never turn invalid input into an open request. */
export function protectedShareCode(input: string): string | undefined {
  if (/[^A-Za-z0-9 -]/.test(input)) return undefined;
  const code = input.replace(/[ -]/g, "").toLowerCase();
  return code.length >= 6 && code.length <= 256 ? code : undefined;
}
