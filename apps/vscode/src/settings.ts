// Settings with a fallback to the names used before the rename (automoto.* -> mewlith.*).
// No VS Code imports, so it is unit-testable.

/** What `WorkspaceConfiguration.inspect()` returns, reduced to the parts we need. */
export interface Inspected<T> {
  globalValue?: T;
  workspaceValue?: T;
  workspaceFolderValue?: T;
}

export function isSet<T>(i: Inspected<T> | undefined): boolean {
  return !!i && (i.globalValue !== undefined || i.workspaceValue !== undefined || i.workspaceFolderValue !== undefined);
}

/** The new setting if the person set it; else their old `automoto.*` value if they set that; else the default. */
export function pickSetting<T>(current: T, inspectedNew: Inspected<T> | undefined, legacy: T | undefined, inspectedOld: Inspected<T> | undefined): T {
  if (isSet(inspectedNew)) return current;
  if (isSet(inspectedOld) && legacy !== undefined) return legacy;
  return current;
}
