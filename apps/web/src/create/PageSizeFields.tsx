import type { PageSizeName, PageSizeValue } from "./pageSize";

export function PageSizeFields({
  idPrefix,
  value,
  onChange,
}: {
  idPrefix: string;
  value: PageSizeValue;
  onChange: (v: PageSizeValue) => void;
}) {
  const set = (patch: Partial<PageSizeValue>) => onChange({ ...value, ...patch });
  return (
    <fieldset className="fields">
      <legend>Page</legend>
      <label htmlFor={`${idPrefix}-size`}>Size</label>
      <select
        id={`${idPrefix}-size`}
        value={value.page_size}
        onChange={(e) => set({ page_size: e.target.value as PageSizeName })}
      >
        <option value="A4">A4</option>
        <option value="Letter">Letter</option>
        <option value="Legal">Legal</option>
        <option value="custom">Custom…</option>
      </select>
      {value.page_size === "custom" && (
        <>
          <label htmlFor={`${idPrefix}-w`}>Width (mm)</label>
          <input
            id={`${idPrefix}-w`}
            type="number"
            min={10}
            max={5000}
            required
            value={value.width_mm}
            onChange={(e) => set({ width_mm: Number(e.target.value) })}
          />
          <label htmlFor={`${idPrefix}-h`}>Height (mm)</label>
          <input
            id={`${idPrefix}-h`}
            type="number"
            min={10}
            max={5000}
            required
            value={value.height_mm}
            onChange={(e) => set({ height_mm: Number(e.target.value) })}
          />
        </>
      )}
      <label htmlFor={`${idPrefix}-orient`}>Orientation</label>
      <select
        id={`${idPrefix}-orient`}
        value={value.orientation}
        onChange={(e) => set({ orientation: e.target.value as PageSizeValue["orientation"] })}
      >
        <option value="portrait">Portrait</option>
        <option value="landscape">Landscape</option>
      </select>
    </fieldset>
  );
}
