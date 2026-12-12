/**
 * Labels for `accounts.tax_type`.
 *
 * The stored value is always rendered alongside the label rather than
 * replaced by it: MCP callers and `create_account` speak in the raw
 * values, so a screen that only showed 免税 would not tell the owner what
 * to type. The field is fixed at creation and this app never branches on
 * it — see TAX_NOTE.
 */
export const TAX_LABEL: Record<string, string> = {
  tax_free: "免税",
  taxable: "应税",
  tax_deferred: "递延",
};

/**
 * What the console is willing to say about tax_type.
 *
 * Deliberately confined to how this application behaves. The design source
 * carried filing advice ("held over a year is tracked separately"); this is
 * a personal finance app with no tax logic behind such a claim, and a
 * sentence about filing reads as advice whether or not it was meant as
 * any. A test asserts the advice vocabulary stays out.
 */
export const TAX_NOTE = "该字段在建账户时固定，之后不可修改。本应用不根据它做任何计算或分类。";
