-- Lab set-up for slice 2b: the do-not-contact list as a table.
-- The owner decided on 2026-12-18 that the file is loaded as a table. In a real tool the person is asked
-- to give the flat file as input or to load the data into a table, so that the test cases can run.
-- Columns follow the header line of demo/data/do_not_contact.csv. The postcode is text, as in addresses.
CREATE TABLE IF NOT EXISTS bookclub.do_not_contact (
  last_name  STRING NOT NULL,
  line1      STRING NOT NULL,
  postcode   STRING NOT NULL,
  added_date DATE   NOT NULL
);
