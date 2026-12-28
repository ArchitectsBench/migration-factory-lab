-- Lab set-up: the made-up source tables for the book club demo.
-- Run once in the lab's own cloud project, then load demo/data/*.csv into the three source tables.
-- Nothing here has been run yet.
CREATE SCHEMA IF NOT EXISTS bookclub OPTIONS (description = 'Made-up source tables for the migration factory lab');

CREATE TABLE IF NOT EXISTS bookclub.members (
  member_id    INT64  NOT NULL,
  household_id INT64  NOT NULL,
  first_name   STRING NOT NULL,
  last_name    STRING NOT NULL,
  birth_date   DATE   NOT NULL,
  status       STRING NOT NULL,   -- ACTIVE, LAPSED, CANCELLED
  member_type  STRING NOT NULL,   -- STANDARD, STAFF
  join_date    DATE   NOT NULL
);

CREATE TABLE IF NOT EXISTS bookclub.addresses (
  member_id    INT64  NOT NULL,
  address_type STRING NOT NULL,   -- HOME, WORK
  line1        STRING NOT NULL,
  city         STRING NOT NULL,
  state        STRING NOT NULL,
  postcode     STRING NOT NULL,
  is_valid     STRING NOT NULL    -- Y, N
);

CREATE TABLE IF NOT EXISTS bookclub.mail_opt_outs (
  member_id    INT64  NOT NULL,
  channel      STRING NOT NULL,   -- MAIL, EMAIL
  opt_out_date DATE   NOT NULL
);

-- The staging table is written by the chain itself (workflow 1), so it is not created here.
-- The do-not-contact list is a file, not a table, on purpose: the conversion has to decide how it gets in.
