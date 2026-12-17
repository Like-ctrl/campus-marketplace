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
    category varchar(50) NOT NULL,
    "condition" varchar(20) NOT NULL,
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
    CONSTRAINT item_status_check CHECK (status IN ('Available', 'Reserved', 'Sold', 'Deleted')),
    CONSTRAINT item_category_check CHECK (category IN ('Textbooks', 'Lab Equipment', 'Electronics', 'Study Supplies', 'Other')),
    CONSTRAINT item_condition_check CHECK ("condition" IN ('New', 'Like New', 'Good', 'Fair', 'Poor')),
    CONSTRAINT item_price_check CHECK (price BETWEEN 0 AND 99999999.99),
    CONSTRAINT item_image_count_check CHECK ("Nimages" >= 0),
    CONSTRAINT item_list_date_check CHECK (
        make_date(list_year, list_month, list_day) BETWEEN DATE '0001-01-01' AND DATE '9999-12-31'
    ),
    CONSTRAINT item_list_time_check CHECK (
        list_hour BETWEEN 0 AND 23 AND list_minute BETWEEN 0 AND 59 AND list_second BETWEEN 0 AND 59
    )
);

-- Normalize any legacy Unavailable listings, then enforce the supported statuses.
UPDATE public."Item"
SET status = 'Available'
WHERE status = 'Unavailable';

ALTER TABLE public."Item" DROP CONSTRAINT IF EXISTS item_status_check;
ALTER TABLE public."Item"
    ADD CONSTRAINT item_status_check
    CHECK (status IN ('Available', 'Reserved', 'Sold', 'Deleted'));

CREATE TABLE public."ItemImage" (
    "IID" uuid NOT NULL REFERENCES public."Item" ("IID") ON DELETE CASCADE,
    "ImageURL" text NOT NULL,
    PRIMARY KEY ("IID", "ImageURL"),
    CONSTRAINT item_image_url_check CHECK (btrim("ImageURL") <> '')
);

CREATE TABLE public."Offer" (
    "OfferID" uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    "UID" uuid NOT NULL REFERENCES public."User" ("UID"),
    "LastActorUID" uuid NOT NULL REFERENCES public."User" ("UID"),
    "IID" uuid NOT NULL REFERENCES public."Item" ("IID") ON DELETE CASCADE,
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

ALTER TABLE public."Offer"
    ADD COLUMN IF NOT EXISTS "LastActorUID" uuid REFERENCES public."User" ("UID");

UPDATE public."Offer" AS offer
SET "LastActorUID" = CASE
    WHEN offer.status = 'Counteroffered' THEN item."UID"
    ELSE offer."UID"
END
FROM public."Item" AS item
WHERE item."IID" = offer."IID"
  AND offer."LastActorUID" IS NULL;

ALTER TABLE public."Offer" ALTER COLUMN "LastActorUID" SET NOT NULL;

CREATE TABLE public."Review" (
    "UID" uuid NOT NULL REFERENCES public."User" ("UID"),
    "IID" uuid NOT NULL REFERENCES public."Item" ("IID") ON DELETE CASCADE,
    comment text,
    "Irating" smallint NOT NULL,
    PRIMARY KEY ("UID", "IID"),
    CONSTRAINT review_rating_check CHECK ("Irating" BETWEEN 1 AND 5)
);

CREATE INDEX item_seller_idx ON public."Item" ("UID");
CREATE INDEX offer_item_idx ON public."Offer" ("IID");
CREATE UNIQUE INDEX offer_one_active_per_buyer_item_idx
    ON public."Offer" ("UID", "IID")
    WHERE status IN ('Pending', 'Counteroffered', 'Accepted');
CREATE INDEX review_item_idx ON public."Review" ("IID");

-- Keep browser roles subject to row-level security.
ALTER TABLE public."User" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."Item" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."ItemImage" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."Offer" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."Review" ENABLE ROW LEVEL SECURITY;

DROP FUNCTION IF EXISTS public.respond_to_offer(uuid, uuid, uuid, text);
DROP FUNCTION IF EXISTS public.respond_to_offer(uuid, uuid, uuid, text, numeric, text, text, smallint, smallint, smallint, smallint, smallint);

CREATE OR REPLACE FUNCTION public.respond_to_offer(
    p_actor_uid uuid,
    p_buyer_uid uuid,
    p_item_id uuid,
    p_decision text,
    p_price numeric DEFAULT NULL,
    p_location text DEFAULT NULL,
    p_note text DEFAULT NULL,
    p_meeting_year smallint DEFAULT NULL,
    p_meeting_month smallint DEFAULT NULL,
    p_meeting_day smallint DEFAULT NULL,
    p_meeting_hour smallint DEFAULT NULL,
    p_meeting_minute smallint DEFAULT NULL
)
RETURNS text
LANGUAGE plpgsql
SECURITY INVOKER
AS $$
DECLARE
    item_owner uuid;
    item_status varchar(50);
    item_price numeric(10, 2);
    item_negotiation boolean;
    pending_offer_id uuid;
    offer_status varchar(50);
    expected_status varchar(50);
    replacement_status varchar(50);
BEGIN
    IF p_decision IS NULL OR p_decision NOT IN ('accept', 'reject', 'counter') THEN
        RAISE EXCEPTION 'INVALID_DECISION';
    END IF;

    SELECT "UID", status, price, negotiation
    INTO item_owner, item_status, item_price, item_negotiation
    FROM public."Item"
    WHERE "IID" = p_item_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'ITEM_NOT_FOUND';
    END IF;
    SELECT "OfferID"
         , status
    INTO pending_offer_id
         , offer_status
    FROM public."Offer"
    WHERE "UID" = p_buyer_uid
      AND "IID" = p_item_id
      AND status IN ('Pending', 'Counteroffered')
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'OFFER_NOT_FOUND';
    END IF;

    IF p_actor_uid = item_owner THEN
        expected_status := 'Pending';
        replacement_status := 'Counteroffered';
    ELSIF p_actor_uid = p_buyer_uid THEN
        expected_status := 'Counteroffered';
        replacement_status := 'Pending';
    ELSE
        RAISE EXCEPTION 'NOT_OFFER_PARTICIPANT';
    END IF;

    IF offer_status <> expected_status THEN
        RAISE EXCEPTION 'OFFER_NOT_YOUR_TURN';
    END IF;

    IF p_decision = 'counter' THEN
        IF item_status <> 'Available' THEN
            RAISE EXCEPTION 'ITEM_NOT_AVAILABLE';
        END IF;
        IF p_price IS NULL OR p_price < 0 OR p_price > 99999999.99
           OR p_location IS NULL OR btrim(p_location) = ''
           OR length(p_location) > 500
           OR length(coalesce(p_note, '')) > 2000
           OR p_meeting_year IS NULL OR p_meeting_month IS NULL OR p_meeting_day IS NULL
           OR p_meeting_hour IS NULL OR p_meeting_minute IS NULL THEN
            RAISE EXCEPTION 'INVALID_COUNTER_TERMS';
        END IF;
        IF NOT item_negotiation AND p_price <> item_price THEN
            RAISE EXCEPTION 'FIXED_PRICE';
        END IF;

        UPDATE public."Offer"
        SET price = p_price,
            location = btrim(p_location),
            note = nullif(btrim(p_note), ''),
            meeting_year = p_meeting_year,
            meeting_month = p_meeting_month,
            meeting_day = p_meeting_day,
            meeting_hour = p_meeting_hour,
            meeting_minute = p_meeting_minute,
            "LastActorUID" = p_actor_uid,
            send_year = extract(year FROM timezone('UTC', now()))::smallint,
            send_month = extract(month FROM timezone('UTC', now()))::smallint,
            send_day = extract(day FROM timezone('UTC', now()))::smallint,
            send_hour = extract(hour FROM timezone('UTC', now()))::smallint,
            send_minute = extract(minute FROM timezone('UTC', now()))::smallint,
            send_second = extract(second FROM timezone('UTC', now()))::smallint,
            status = replacement_status
        WHERE "OfferID" = pending_offer_id AND status = expected_status;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'OFFER_NOT_YOUR_TURN';
        END IF;
        RETURN replacement_status;
    END IF;

    IF p_decision = 'accept' THEN
        IF item_status <> 'Available' THEN
            RAISE EXCEPTION 'ITEM_NOT_AVAILABLE';
        END IF;
        UPDATE public."Item"
        SET status = 'Reserved'
        WHERE "IID" = p_item_id AND status = 'Available';

        IF NOT FOUND THEN
            RAISE EXCEPTION 'ITEM_NOT_AVAILABLE';
        END IF;

        UPDATE public."Offer"
        SET status = 'Accepted'
        WHERE "OfferID" = pending_offer_id AND status = expected_status;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'OFFER_NOT_YOUR_TURN';
        END IF;

        RETURN 'Accepted';
    END IF;

    UPDATE public."Offer"
    SET status = 'Rejected'
    WHERE "OfferID" = pending_offer_id AND status = expected_status;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'OFFER_NOT_YOUR_TURN';
    END IF;

    RETURN 'Rejected';
END;
$$;

REVOKE ALL ON FUNCTION public.respond_to_offer(uuid, uuid, uuid, text, numeric, text, text, smallint, smallint, smallint, smallint, smallint) FROM PUBLIC;

DROP FUNCTION IF EXISTS public.change_item_availability(uuid, uuid, text);

CREATE FUNCTION public.change_item_availability(
    p_seller_uid uuid,
    p_item_id uuid,
    p_new_status text
)
RETURNS text
LANGUAGE plpgsql
SECURITY INVOKER
AS $$
DECLARE
    item_owner uuid;
    current_status varchar(50);
BEGIN
    IF p_new_status IS NULL OR p_new_status NOT IN ('Available', 'Sold') THEN
        RAISE EXCEPTION 'INVALID_STATUS';
    END IF;

    SELECT "UID", status
    INTO item_owner, current_status
    FROM public."Item"
    WHERE "IID" = p_item_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'ITEM_NOT_FOUND';
    END IF;
    IF item_owner <> p_seller_uid THEN
        RAISE EXCEPTION 'NOT_ITEM_OWNER';
    END IF;
    IF current_status NOT IN ('Available', 'Reserved') THEN
        RAISE EXCEPTION 'INVALID_STATUS_TRANSITION';
    END IF;
    IF current_status = 'Available' AND p_new_status = 'Available' THEN
        RETURN 'Available';
    END IF;

    IF current_status = 'Reserved' AND p_new_status = 'Available' THEN
        UPDATE public."Offer"
        SET status = 'Canceled'
        WHERE "IID" = p_item_id AND status = 'Accepted';
    ELSIF p_new_status = 'Sold' THEN
        UPDATE public."Offer"
        SET status = 'Rejected'
        WHERE "IID" = p_item_id AND status IN ('Pending', 'Counteroffered');
    END IF;

    UPDATE public."Item"
    SET status = p_new_status
    WHERE "IID" = p_item_id AND status = current_status;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'INVALID_STATUS_TRANSITION';
    END IF;

    RETURN p_new_status;
END;
$$;

REVOKE ALL ON FUNCTION public.change_item_availability(uuid, uuid, text) FROM PUBLIC;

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
        REVOKE ALL ON FUNCTION public.respond_to_offer(uuid, uuid, uuid, text, numeric, text, text, smallint, smallint, smallint, smallint, smallint) FROM anon;
        REVOKE ALL ON FUNCTION public.change_item_availability(uuid, uuid, text) FROM anon;
    END IF;
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'authenticated') THEN
        REVOKE ALL ON FUNCTION public.change_account_password(uuid, text, text) FROM authenticated;
        REVOKE ALL ON FUNCTION public.respond_to_offer(uuid, uuid, uuid, text, numeric, text, text, smallint, smallint, smallint, smallint, smallint) FROM authenticated;
        REVOKE ALL ON FUNCTION public.change_item_availability(uuid, uuid, text) FROM authenticated;
    END IF;
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'service_role') THEN
        GRANT SELECT, INSERT ON public."User" TO service_role;
        GRANT UPDATE ("Fname", "LName", "PhoneNumber", "ProfilePicture", password)
            ON public."User" TO service_role;
        GRANT EXECUTE ON FUNCTION public.change_account_password(uuid, text, text) TO service_role;
        GRANT EXECUTE ON FUNCTION public.respond_to_offer(uuid, uuid, uuid, text, numeric, text, text, smallint, smallint, smallint, smallint, smallint) TO service_role;
        GRANT EXECUTE ON FUNCTION public.change_item_availability(uuid, uuid, text) TO service_role;
    END IF;
END
$$;

COMMIT;
