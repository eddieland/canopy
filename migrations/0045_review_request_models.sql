-- The models the operator chose for a review request when more than one (DESIGN §13, §21): it is reviewed once on
-- each, at the same head, side by side, each review keeping its own draft. One model alone stays in
-- `review_requests.model`, and a request with no row here is reviewed as before. Set only by the operator, with
-- `canopy start URL --review --model` given more than once, and never by an agent; asking again with a model replaces
-- the request's set. A request has several models or several personas, never both.
CREATE TABLE review_request_models (
    request_id  INTEGER NOT NULL REFERENCES review_requests(id),
    model       TEXT NOT NULL,
    PRIMARY KEY (request_id, model)
);
