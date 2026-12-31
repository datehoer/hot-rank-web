CREATE SCHEMA IF NOT EXISTS newsletter;
SET LOCAL search_path = newsletter;
CREATE TABLE IF NOT EXISTS clock (singleton bool PRIMARY KEY DEFAULT true CHECK(singleton), frozen timestamptz);
CREATE SEQUENCE IF NOT EXISTS publish_seq;
CREATE TABLE IF NOT EXISTS issues (
 id bigserial PRIMARY KEY, number text UNIQUE NOT NULL, date date NOT NULL, slot text NOT NULL CHECK(slot IN ('morning','evening')),
 version integer NOT NULL CHECK(version>0), validated boolean NOT NULL, state text NOT NULL CHECK(state IN ('private','published','withdrawn')),
 publication bigint UNIQUE, published_at timestamptz, items jsonb NOT NULL, minutes int NOT NULL, pdf bytea NOT NULL, cover bytea,
 UNIQUE(date,slot), CHECK(state<>'published' OR (validated AND published_at IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS rejections (
 id bigserial PRIMARY KEY, number text NOT NULL, reason text NOT NULL, created_at timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS subscribers (
 id bigserial PRIMARY KEY, email text UNIQUE NOT NULL, status text NOT NULL CHECK(status IN ('pending','active','paused','unsubscribed')),
 slot text NOT NULL DEFAULT 'both' CHECK(slot IN ('both','morning','evening')),
 format text NOT NULL DEFAULT 'light' CHECK(format IN ('light','full','brief')),
 weekdays boolean NOT NULL DEFAULT false, lang text NOT NULL DEFAULT 'zh' CHECK(lang IN ('zh','en')),
 created_at timestamptz NOT NULL, confirmed_at timestamptz, eligible_since timestamptz, eligible_after_issue bigint NOT NULL DEFAULT 0, paused_until timestamptz,
 unsubscribed_at timestamptz, suppressed text
);
CREATE TABLE IF NOT EXISTS tokens (
 preferences jsonb, correction_digest text UNIQUE, digest text PRIMARY KEY, subscriber_id bigint NOT NULL REFERENCES subscribers, purpose text NOT NULL,
 issue_id bigint REFERENCES issues, expires_at timestamptz NOT NULL, used_at timestamptz, created_at timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS feedback (
 subscriber_id bigint REFERENCES subscribers, issue_id bigint REFERENCES issues, rating int NOT NULL CHECK(rating BETWEEN 1 AND 3),
 comment text NOT NULL, updated_at timestamptz NOT NULL, PRIMARY KEY(subscriber_id,issue_id)
);
CREATE TABLE IF NOT EXISTS downloads (issue_id bigint REFERENCES issues, created_at timestamptz NOT NULL);
CREATE TABLE IF NOT EXISTS batches (
 issue_id bigint PRIMARY KEY REFERENCES issues, paused bool NOT NULL DEFAULT false, created_at timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS deliveries (
 id bigserial PRIMARY KEY, subscriber_id bigint REFERENCES subscribers, issue_id bigint NOT NULL REFERENCES issues,
 kind text NOT NULL CHECK(kind IN ('first','regular','manual','test')), channel text NOT NULL DEFAULT 'email',
 status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','submitted','received','delayed','failed','unknown','skipped','bounced','complaint')),
 reason text NOT NULL DEFAULT '', attempts integer NOT NULL DEFAULT 0, retry_at timestamptz, created_at timestamptz NOT NULL,
 submitted_at timestamptz, received_at timestamptz, message_id text UNIQUE, CHECK((kind='test')=(subscriber_id IS NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS once_per_issue ON deliveries(subscriber_id,issue_id,channel) WHERE kind IN ('regular','first');
CREATE INDEX IF NOT EXISTS runnable ON deliveries(status,retry_at);
CREATE TABLE IF NOT EXISTS events (
 id bigserial PRIMARY KEY, created_at timestamptz NOT NULL, action text NOT NULL, reason text NOT NULL DEFAULT '',
 subscriber_id bigint REFERENCES subscribers, issue_id bigint REFERENCES issues, delivery_id bigint REFERENCES deliveries, receipt text UNIQUE
);
CREATE TABLE IF NOT EXISTS rate_limits (key text NOT NULL, created_at timestamptz NOT NULL);
CREATE INDEX IF NOT EXISTS limits_by_key ON rate_limits(key,created_at);

-- New fields are null for SMTP. Keep provider identifiers out of public responses.
ALTER TABLE deliveries ADD COLUMN IF NOT EXISTS resend_ref text;
ALTER TABLE deliveries ADD COLUMN IF NOT EXISTS resend_id text;
ALTER TABLE deliveries ADD COLUMN IF NOT EXISTS broadcast_id text;
CREATE UNIQUE INDEX IF NOT EXISTS resend_ref_idx ON deliveries(resend_ref) WHERE resend_ref IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS resend_id_idx ON deliveries(resend_id) WHERE resend_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS broadcast_recipient ON deliveries(broadcast_id,subscriber_id) WHERE broadcast_id IS NOT NULL;
ALTER TABLE subscribers ADD COLUMN IF NOT EXISTS resend_contact text;
CREATE UNIQUE INDEX IF NOT EXISTS resend_contact_idx ON subscribers(resend_contact) WHERE resend_contact IS NOT NULL;
-- Stable across logins for matching a reader's saved drafts. Never a credential.
ALTER TABLE subscribers ADD COLUMN IF NOT EXISTS reader_key uuid NOT NULL DEFAULT gen_random_uuid();
CREATE UNIQUE INDEX IF NOT EXISTS subscriber_reader_key ON subscribers(reader_key);

-- Notices do not count as issue deliveries. Track only the provider reference
-- and subscriber ID, never an address or a plaintext management link.
CREATE TABLE IF NOT EXISTS demo_notices (
 resend_id text PRIMARY KEY, subscriber_id bigint NOT NULL REFERENCES subscribers,
 created_at timestamptz NOT NULL, next_check timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS demo_notices_due ON demo_notices(next_check);
ALTER TABLE deliveries ADD COLUMN IF NOT EXISTS demo_next_check timestamptz;
CREATE INDEX IF NOT EXISTS demo_send_budget ON events(created_at) WHERE action='pilot_send';

-- Test billing has an independent lifecycle. No record means a free reader.
CREATE TABLE IF NOT EXISTS stripe_test_memberships (
 subscriber_id bigint PRIMARY KEY REFERENCES subscribers,
 reference uuid NOT NULL UNIQUE,
 plan text CHECK (plan IN ('month','year')),
 checkout_id text UNIQUE,
 subscription_id text UNIQUE,
 status text NOT NULL DEFAULT 'free' CHECK (status IN
 ('free','trialing','active','past_due','canceled','incomplete','incomplete_expired','paused','unpaid')),
 period_end timestamptz,
 cancel_at_period_end boolean NOT NULL DEFAULT false,
 trial_used boolean NOT NULL DEFAULT false,
 created_at timestamptz NOT NULL DEFAULT now()
);
-- NULL marks a checkout created before the site set the language and hid Link.
ALTER TABLE stripe_test_memberships ADD COLUMN IF NOT EXISTS checkout_locale text
 CHECK (checkout_locale IN ('zh','en'));
-- Existing sessions did not prefill email. Never copy the address into billing state.
ALTER TABLE stripe_test_memberships ADD COLUMN IF NOT EXISTS checkout_prefill boolean NOT NULL DEFAULT false;
CREATE TABLE IF NOT EXISTS stripe_test_events (
 event_id text PRIMARY KEY, received_at timestamptz NOT NULL DEFAULT now()
);

-- Signing in does not opt a reader in to mail. A new code replaces the previous
-- code for that address. The browser gets the challenge ID and the mailbox gets
-- the digits. Neither value nor the session cookie is stored here in plaintext.
CREATE TABLE IF NOT EXISTS reader_logins (
 subscriber_id bigint PRIMARY KEY REFERENCES subscribers ON DELETE CASCADE,
 request_digest text UNIQUE NOT NULL, code_digest text NOT NULL,
 attempts_left smallint NOT NULL CHECK(attempts_left BETWEEN 0 AND 5),
 expires_at timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS reader_sessions (
 digest text PRIMARY KEY, subscriber_id bigint NOT NULL REFERENCES subscribers ON DELETE CASCADE,
 account_id text NOT NULL UNIQUE, expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS reader_session_expiry ON reader_sessions(expires_at);
ALTER TABLE reader_sessions
 ADD COLUMN IF NOT EXISTS device_id uuid NOT NULL DEFAULT gen_random_uuid(),
 ADD COLUMN IF NOT EXISTS browser text NOT NULL DEFAULT 'Unknown',
 ADD COLUMN IF NOT EXISTS platform text NOT NULL DEFAULT 'Unknown',
 ADD COLUMN IF NOT EXISTS signed_in_at timestamptz,
 ADD COLUMN IF NOT EXISTS last_active_at timestamptz,
 ADD COLUMN IF NOT EXISTS cookie_expires_at timestamptz;
-- Old logins had a fixed 30-day lifetime. Keep their original expiry, even
-- for already-expired sessions, and never restart the clock during migration.
UPDATE reader_sessions
 SET signed_in_at=expires_at-interval '30 days', last_active_at=expires_at-interval '30 days',
     cookie_expires_at=expires_at
 WHERE signed_in_at IS NULL;
ALTER TABLE reader_sessions
 ALTER COLUMN signed_in_at SET DEFAULT statement_timestamp(), ALTER COLUMN signed_in_at SET NOT NULL,
 ALTER COLUMN last_active_at SET DEFAULT statement_timestamp(), ALTER COLUMN last_active_at SET NOT NULL,
 ALTER COLUMN cookie_expires_at SET DEFAULT statement_timestamp()+interval '30 days',
 ALTER COLUMN cookie_expires_at SET NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS reader_device_id ON reader_sessions(device_id);
CREATE INDEX IF NOT EXISTS reader_devices ON reader_sessions(subscriber_id,last_active_at DESC);

-- Reader display preferences survive session rotation and email unsubscribe.
CREATE TABLE IF NOT EXISTS reader_layouts (
 subscriber_id bigint PRIMARY KEY REFERENCES subscribers ON DELETE CASCADE,
 layout jsonb NOT NULL CHECK(jsonb_typeof(layout) = 'object')
);
