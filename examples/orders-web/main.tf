# Small architecture example for Studio. These excerpts are not a deployment.
resource "aws_cloudfront_distribution" "storefront" {
  origin {
    domain_name = aws_s3_bucket.website.bucket_regional_domain_name
  }
  origin {
    domain_name = aws_apigatewayv2_api.orders_api.api_endpoint
  }
}

resource "aws_s3_bucket" "website" {}
resource "aws_s3_bucket" "uploads" {}
resource "aws_apigatewayv2_api" "orders_api" {
  body = jsonencode({
    paths = {
      "/orders" = { post = { "x-amazon-apigateway-integration" = {
        uri = aws_lambda_function.create_order.invoke_arn
      } } }
      "/orders/{id}" = { get = { "x-amazon-apigateway-integration" = {
        uri = aws_lambda_function.read_order.invoke_arn
      } } }
    }
  })
}

resource "aws_lambda_function" "create_order" {
  environment {
    variables = {
      UPLOADS = aws_s3_bucket.uploads.id
      TABLE   = aws_dynamodb_table.orders.name
      QUEUE   = aws_sqs_queue.pending.url
    }
  }
}

resource "aws_lambda_function" "read_order" {
  environment {
    variables = {
      TABLE = aws_dynamodb_table.orders.name
    }
  }
}

resource "aws_lambda_function" "fill_order" {
  environment {
    variables = {
      TABLE = aws_dynamodb_table.orders.name
    }
  }
}

resource "aws_dynamodb_table" "orders" {}
resource "aws_sqs_queue" "pending" {
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.failed.arn
    maxReceiveCount = 3
  })
}
resource "aws_sqs_queue" "failed" {}
resource "aws_lambda_event_source_mapping" "worker" {
  event_source_arn = aws_sqs_queue.pending.arn
  function_name    = aws_lambda_function.fill_order.arn
}
