BEGIN;

CREATE TABLE public."User" (
    "UID" uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email varchar(255) NOT NULL UNIQUE,
    password text NOT NULL,
    "Fname" varchar(100) NOT NULL,
    "LName" varchar(100) NOT NULL,
    "PhoneNumber" varchar(30),
    "ProfilePicture" text,
    "Urating" numeric(3, 2),
    CONSTRAINT user_email_normalized_check CHECK (email <> '' AND email = lower(btrim(email))),
    CONSTRAINT user_rating_check CHECK ("Urating" BETWEEN 1 AND 5)
);

CREATE TABLE public."Item" (
    "IID" uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    quantity integer NOT NULL DEFAULT 1,
    status varchar(50) NOT NULL DEFAULT 'Available',
    price numeric(10, 2) NOT NULL,
    name varchar(255) NOT NULL,
    description text NOT NULL,
    negotiation boolean NOT NULL DEFAULT false,
    "Nimages" integer NOT NULL DEFAULT 0,
    "UID" uuid NOT NULL REFERENCES public."User" ("UID"),
    list_year smallint NOT NULL,
    list_month smallint NOT NULL,
    list_day smallint NOT NULL,
    list_hour smallint NOT NULL,
    list_minute smallint NOT NULL,
    list_second smallint NOT NULL,
    CONSTRAINT item_quantity_check CHECK (quantity >= 0),
    CONSTRAINT item_status_check CHECK (status IN ('Available', 'Reserved', 'Sold', 'Unavailable')),
    CONSTRAINT item_price_check CHECK (price BETWEEN 0 AND 99999999.99),
    CONSTRAINT item_image_count_check CHECK ("Nimages" >= 0),
    CONSTRAINT item_list_date_check CHECK (
        make_date(list_year, list_month, list_day) BETWEEN DATE '0001-01-01' AND DATE '9999-12-31'
    ),
    CONSTRAINT item_list_time_check CHECK (
        list_hour BETWEEN 0 AND 23 AND list_minute BETWEEN 0 AND 59 AND list_second BETWEEN 0 AND 59
    )
);

CREATE TABLE public."ItemImage" (
    "IID" uuid NOT NULL REFERENCES public."Item" ("IID") ON DELETE CASCADE,
    "ImageURL" text NOT NULL,
    PRIMARY KEY ("IID", "ImageURL"),
    CONSTRAINT item_image_url_check CHECK (btrim("ImageURL") <> '')
);

CREATE TABLE public."Offer" (
    "UID" uuid NOT NULL REFERENCES public."User" ("UID"),
    "IID" uuid NOT NULL REFERENCES public."Item" ("IID"),
    note text,
    status varchar(50) NOT NULL DEFAULT 'Pending',
    price numeric(10, 2) NOT NULL,
    location text NOT NULL,
    meeting_year smallint NOT NULL,
    meeting_month smallint NOT NULL,
    meeting_day smallint NOT NULL,
    meeting_hour smallint NOT NULL,
    meeting_minute smallint NOT NULL,
    send_year smallint NOT NULL,
    send_month smallint NOT NULL,
    send_day smallint NOT NULL,
    send_hour smallint NOT NULL,
    send_minute smallint NOT NULL,
    send_second smallint NOT NULL,
    PRIMARY KEY ("UID", "IID"),
    CONSTRAINT offer_status_check CHECK (status IN ('Pending', 'Counteroffered', 'Accepted', 'Rejected', 'Canceled')),
    CONSTRAINT offer_price_check CHECK (price BETWEEN 0 AND 99999999.99),
    CONSTRAINT offer_location_check CHECK (btrim(location) <> ''),
    CONSTRAINT offer_meeting_date_check CHECK (
        make_date(meeting_year, meeting_month, meeting_day) BETWEEN DATE '0001-01-01' AND DATE '9999-12-31'
    ),
    CONSTRAINT offer_meeting_time_check CHECK (meeting_hour BETWEEN 0 AND 23 AND meeting_minute BETWEEN 0 AND 59),
    CONSTRAINT offer_send_date_check CHECK (
        make_date(send_year, send_month, send_day) BETWEEN DATE '0001-01-01' AND DATE '9999-12-31'
    ),
    CONSTRAINT offer_send_time_check CHECK (
        send_hour BETWEEN 0 AND 23 AND send_minute BETWEEN 0 AND 59 AND send_second BETWEEN 0 AND 59
    )
);

CREATE TABLE public."Review" (
    "UID" uuid NOT NULL REFERENCES public."User" ("UID"),
    "IID" uuid NOT NULL REFERENCES public."Item" ("IID"),
    comment text,
    "Irating" smallint NOT NULL,
    PRIMARY KEY ("UID", "IID"),
    CONSTRAINT review_rating_check CHECK ("Irating" BETWEEN 1 AND 5)
);

CREATE INDEX item_seller_idx ON public."Item" ("UID");
CREATE INDEX offer_item_idx ON public."Offer" ("IID");
CREATE INDEX review_item_idx ON public."Review" ("IID");

-- Keep browser roles subject to row-level security.
ALTER TABLE public."User" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."Item" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."ItemImage" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."Offer" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."Review" ENABLE ROW LEVEL SECURITY;

CREATE OR REPLACE FUNCTION public.change_account_password(
    account_uid uuid,
    expected_hash text,
    replacement_hash text
)
RETURNS boolean
LANGUAGE sql
SECURITY INVOKER
AS $$
    WITH updated AS (
        UPDATE public."User"
        SET password = replacement_hash
        WHERE "UID" = account_uid AND password = expected_hash
        RETURNING 1
    )
    SELECT EXISTS (SELECT 1 FROM updated);
$$;

REVOKE ALL ON FUNCTION public.change_account_password(uuid, text, text) FROM PUBLIC;

-- The server-side Supabase key uses service_role, which bypasses RLS but needs table grants.
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON FUNCTION public.change_account_password(uuid, text, text) FROM anon;
    END IF;
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'authenticated') THEN
        REVOKE ALL ON FUNCTION public.change_account_password(uuid, text, text) FROM authenticated;
    END IF;
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'service_role') THEN
        GRANT SELECT, INSERT ON public."User" TO service_role;
        GRANT UPDATE ("Fname", "LName", "PhoneNumber", "ProfilePicture", password)
            ON public."User" TO service_role;
        GRANT EXECUTE ON FUNCTION public.change_account_password(uuid, text, text) TO service_role;
    END IF;
END
$$;

COMMIT;
