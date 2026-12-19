export interface Platform {
  storage: {
    get(key: string): Promise<string | null>;
    set(key: string, value: string): Promise<void>;
    remove(key: string): Promise<void>;
  };
  getMicrophone(): Promise<MediaStream | null>;
  notify(title: string, body: string): Promise<void>;
  openUrl(url: string): void;
  /** Only where the app cannot leave its own page (the extension's side panel): opens `url` in a new tab and calls
   *  `changed` each time that tab finishes loading a page or closes. The returned function stops listening. */
  openTab?(url: string, changed: (closed: boolean) => void): () => void;
  scheduleReminder(when: number | Date, message: string): Promise<void>;
}

let current: Platform | null = null;

export function setPlatform(p: Platform): void {
  current = p;
}

export function getPlatform(): Platform {
  if (!current) throw new Error('platform not initialized');
  return current;
}

export const platform = new Proxy({} as Platform, {
  get(_target, prop) {
    const p = getPlatform() as unknown as Record<string, unknown>;
    const v = p[prop as string];
    return typeof v === 'function' ? (v as (...a: unknown[]) => unknown).bind(p) : v;
  },
});
