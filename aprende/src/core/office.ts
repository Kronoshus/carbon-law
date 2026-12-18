import firm from './office.json';

export type Office = (typeof firm.offices)[number];

/** The firm's two offices (a client signs at the one they choose when booking), its phone and its office hours. The backend
 * reads the same file for its emails and reminders. */
export const OFFICE = firm;
export const OFFICES: Office[] = firm.offices;
export const officeById = (id: string | null | undefined): Office =>
  OFFICES.find((o) => o.id === id) ?? OFFICES.find((o) => o.id === firm.default_office)!;
export const officeAddress = (o: Office) => `${firm.name}, ${o.street}, ${o.city}`;
export const officeMap = (o: Office) => `https://maps.google.com/?q=${`${o.street} ${o.city}`.replace(/,/g, '').split(/\s+/).join('+')}`;
export const officeTel = `tel:+1${firm.phone.replace(/\D/g, '')}`;
