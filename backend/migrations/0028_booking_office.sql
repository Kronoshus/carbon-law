-- 0028: a signing's office (Los Angeles or Chino Hills, ids in aprende/src/core/office.json), chosen by the client when
-- booking. NULL for a consultation, and for a signing booked before there were two offices: those are at Chino Hills.
ALTER TABLE bookings ADD COLUMN office TEXT
