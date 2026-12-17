DROP SCHEMA IF EXISTS raw CASCADE;
DROP TABLE IF EXISTS order_reviews, order_payments, order_items, orders,
    products, sellers, customers, product_categories CASCADE;

CREATE TABLE product_categories (
    category_name          text PRIMARY KEY,
    category_name_english  text NOT NULL
);
COMMENT ON TABLE  product_categories IS 'Product category lookup. category_name is Portuguese; use category_name_english when showing categories to users.';
COMMENT ON COLUMN product_categories.category_name IS 'Portuguese category key, e.g. cama_mesa_banho';
COMMENT ON COLUMN product_categories.category_name_english IS 'English category name, e.g. bed_bath_table';

CREATE TABLE customers (
    customer_id         text PRIMARY KEY,
    customer_unique_id  text NOT NULL,
    zip_code_prefix     text NOT NULL,
    city                text NOT NULL,
    state               char(2) NOT NULL
);
COMMENT ON TABLE  customers IS 'One row per order-level customer record. The same real person gets a new customer_id for every order; use customer_unique_id to count distinct people or repeat buyers.';
COMMENT ON COLUMN customers.customer_id IS 'Order-level customer key (one per order). Joins to orders.customer_id';
COMMENT ON COLUMN customers.customer_unique_id IS 'Stable id of the real person across orders. Use COUNT(DISTINCT customer_unique_id) for number of customers';
COMMENT ON COLUMN customers.state IS 'Two-letter Brazilian state code, e.g. SP, RJ, MG';

CREATE TABLE sellers (
    seller_id        text PRIMARY KEY,
    zip_code_prefix  text NOT NULL,
    city             text NOT NULL,
    state            char(2) NOT NULL
);
COMMENT ON TABLE  sellers IS 'Marketplace sellers (merchants) who ship order items.';
COMMENT ON COLUMN sellers.state IS 'Two-letter Brazilian state code';

CREATE TABLE products (
    product_id          text PRIMARY KEY,
    category_name       text REFERENCES product_categories(category_name),
    name_length         integer,
    description_length  integer,
    photos_qty          integer,
    weight_g            integer,
    length_cm           integer,
    height_cm           integer,
    width_cm            integer
);
COMMENT ON TABLE  products IS 'Product catalog. Products have no human-readable name in this dataset; identify them by product_id and category.';
COMMENT ON COLUMN products.category_name IS 'Portuguese category key; join product_categories for the English name. May be NULL';
COMMENT ON COLUMN products.name_length IS 'Number of characters in the product title (not the title itself)';
COMMENT ON COLUMN products.weight_g IS 'Product weight in grams';

CREATE TABLE orders (
    order_id                  text PRIMARY KEY,
    customer_id               text NOT NULL REFERENCES customers(customer_id),
    order_status              text NOT NULL,
    purchased_at              timestamp NOT NULL,
    approved_at               timestamp,
    delivered_to_carrier_at   timestamp,
    delivered_to_customer_at  timestamp,
    estimated_delivery_at     timestamp
);
COMMENT ON TABLE  orders IS 'One row per order. Revenue is NOT stored here; sum order_items.price (product revenue) or order_payments.payment_value (amount paid incl. freight).';
COMMENT ON COLUMN orders.order_status IS 'One of: delivered, shipped, canceled, unavailable, invoiced, processing, created, approved';
COMMENT ON COLUMN orders.purchased_at IS 'When the customer placed the order. Use this for sales-by-date questions';
COMMENT ON COLUMN orders.delivered_to_customer_at IS 'Actual delivery time; NULL if not delivered';
COMMENT ON COLUMN orders.estimated_delivery_at IS 'Delivery date promised to the customer. Late delivery = delivered_to_customer_at > estimated_delivery_at';

CREATE TABLE order_items (
    order_id          text NOT NULL REFERENCES orders(order_id),
    order_item_id     integer NOT NULL,
    product_id        text NOT NULL REFERENCES products(product_id),
    seller_id         text NOT NULL REFERENCES sellers(seller_id),
    shipping_limit_at timestamp,
    price             numeric(10,2) NOT NULL,
    freight_value     numeric(10,2) NOT NULL,
    PRIMARY KEY (order_id, order_item_id)
);
COMMENT ON TABLE  order_items IS 'Line items. One row per unit sold: an order with 2 units of the same product has 2 rows. COUNT(*) = units sold; SUM(price) = product revenue.';
COMMENT ON COLUMN order_items.order_item_id IS 'Sequential item number within the order (1, 2, 3, ...)';
COMMENT ON COLUMN order_items.price IS 'Item price in BRL, excluding freight';
COMMENT ON COLUMN order_items.freight_value IS 'Shipping cost charged for this item in BRL';

CREATE TABLE order_payments (
    order_id              text NOT NULL REFERENCES orders(order_id),
    payment_sequential    integer NOT NULL,
    payment_type          text NOT NULL,
    payment_installments  integer NOT NULL,
    payment_value         numeric(10,2) NOT NULL,
    PRIMARY KEY (order_id, payment_sequential)
);
COMMENT ON TABLE  order_payments IS 'Payments for each order. An order can be paid with several methods (several rows).';
COMMENT ON COLUMN order_payments.payment_type IS 'One of: credit_card, boleto, voucher, debit_card, not_defined';
COMMENT ON COLUMN order_payments.payment_installments IS 'Number of installments chosen by the customer';
COMMENT ON COLUMN order_payments.payment_value IS 'Amount paid in BRL (includes freight)';

CREATE TABLE order_reviews (
    review_id        text NOT NULL,
    order_id         text NOT NULL REFERENCES orders(order_id),
    review_score     smallint NOT NULL CHECK (review_score BETWEEN 1 AND 5),
    comment_title    text,
    comment_message  text,
    created_at       timestamp,
    answered_at      timestamp,
    PRIMARY KEY (review_id, order_id)
);
COMMENT ON TABLE  order_reviews IS 'Customer satisfaction reviews, 1 (worst) to 5 (best). Most orders have one review.';
COMMENT ON COLUMN order_reviews.comment_message IS 'Free-text review in Portuguese; often NULL';

CREATE SCHEMA raw;
CREATE VIEW raw.olist_customers_dataset AS
  SELECT customer_id, customer_unique_id, zip_code_prefix AS customer_zip_code_prefix,
         city AS customer_city, state::text AS customer_state FROM public.customers;
CREATE VIEW raw.olist_sellers_dataset AS
  SELECT seller_id, zip_code_prefix AS seller_zip_code_prefix, city AS seller_city,
         state::text AS seller_state FROM public.sellers;
CREATE VIEW raw.olist_products_dataset AS
  SELECT product_id, category_name AS product_category_name, name_length AS product_name_lenght,
         description_length AS product_description_lenght, photos_qty AS product_photos_qty,
         weight_g AS product_weight_g, length_cm AS product_length_cm,
         height_cm AS product_height_cm, width_cm AS product_width_cm FROM public.products;
CREATE VIEW raw.olist_orders_dataset AS
  SELECT order_id, customer_id, order_status, purchased_at AS order_purchase_timestamp,
         approved_at AS order_approved_at, delivered_to_carrier_at AS order_delivered_carrier_date,
         delivered_to_customer_at AS order_delivered_customer_date,
         estimated_delivery_at AS order_estimated_delivery_date FROM public.orders;
CREATE VIEW raw.olist_order_items_dataset AS
  SELECT order_id, order_item_id, product_id, seller_id, shipping_limit_at AS shipping_limit_date,
         price, freight_value FROM public.order_items;
CREATE VIEW raw.olist_order_payments_dataset AS
  SELECT order_id, payment_sequential, payment_type, payment_installments, payment_value
  FROM public.order_payments;
CREATE VIEW raw.olist_order_reviews_dataset AS
  SELECT review_id, order_id, review_score, comment_title AS review_comment_title,
         comment_message AS review_comment_message, created_at AS review_creation_date,
         answered_at AS review_answer_timestamp FROM public.order_reviews;
CREATE VIEW raw.product_category_name_translation AS
  SELECT category_name AS product_category_name, category_name_english AS product_category_name_english
  FROM public.product_categories;
