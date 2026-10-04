/** A readable message from a FastAPI error body: a string `detail`, or the first few
 * validation errors ("salary_floor: Input should be greater than or equal to 0"). */
export function describeError(body: unknown, status: number): string {
  if (body && typeof body === "object" && "detail" in body) {
    const { detail } = body;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      const messages = detail.slice(0, 3).map((item: unknown) => {
        if (!item || typeof item !== "object") return String(item);
        const loc = "loc" in item && Array.isArray(item.loc) ? item.loc.filter((part) => part !== "body").join(".") : "";
        const msg = "msg" in item && typeof item.msg === "string" ? item.msg.replace(/^Value error, /, "") : "invalid";
        return loc ? `${loc}: ${msg}` : msg;
      });
      if (messages.length) return messages.join("; ");
    }
  }
  return `HTTP ${String(status)}`;
}
