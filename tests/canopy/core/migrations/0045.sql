-- sha256 of 0045_review_request_models.sql: b59ea16332ace552e97368cf12f1876d745c13f11c03effb2c2370b768641cb5

INSERT INTO review_request_models (request_id, model)
VALUES ((SELECT min(id) FROM review_requests), 'acme/strong@high');
