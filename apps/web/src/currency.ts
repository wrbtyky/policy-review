export const money = (value: number | null | undefined) => value == null
  ? "待核实"
  : new Intl.NumberFormat("zh-CN", {style: "currency", currency: "CNY", minimumFractionDigits: 2, maximumFractionDigits: 2}).format(value);

export function sumAmounts(values: Array<number | null | undefined>): number | null {
  if (!values.length || values.some((value) => value == null)) return null;
  return values.reduce<number>((total, value) => total + Math.round(value! * 100), 0) / 100;
}
