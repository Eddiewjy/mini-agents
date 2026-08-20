"use strict";
// Structured error layer — mirrors bytedcli src/utils/error/*.
// Error codes are strings (not enums) so JSON output stays flexible:
//   {DOMAIN}_INPUT_ERROR / {DOMAIN}_NOT_FOUND / {DOMAIN}_ERROR / HTTP_ERROR / SCHEMA_PARSE_ERROR

class AppError extends Error {
  constructor(message, options = {}) {
    super(message);
    this.name = "AppError";
    this.code = options.code;
    this.statusCode = options.statusCode;
    this.endpoint = options.endpoint;
    this.hint = options.hint; // copy-pasteable fix suggestion; required for *_INPUT_ERROR
    this.details = options.details;
    this.cause = options.cause;
  }
}

class HttpError extends AppError {
  constructor(message, options = {}) {
    super(message, { ...options, code: options.code ?? "HTTP_ERROR" });
    this.name = "HttpError";
  }
}

// Any thrown value -> AppError, so the top-level catch never loses context.
function toAppError(error) {
  if (error instanceof AppError) return error;
  if (error instanceof Error) return new AppError(error.message, { cause: error });
  return new AppError(String(error));
}

// AppError -> plain JSON payload embedded in the machine-readable envelope.
function toErrorPayload(error, context = {}) {
  const appError = toAppError(error);
  const payload = { message: appError.message };
  if (appError.code !== undefined) payload.code = appError.code;
  if (appError.statusCode !== undefined) payload.status_code = appError.statusCode;
  if (appError.endpoint ?? context.endpoint) payload.endpoint = appError.endpoint ?? context.endpoint;
  if (appError.hint) payload.hint = appError.hint;
  if (appError.details !== undefined) payload.details = appError.details;
  return payload;
}

module.exports = { AppError, HttpError, toAppError, toErrorPayload };
