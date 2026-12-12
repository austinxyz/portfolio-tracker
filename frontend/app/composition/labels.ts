/** The group a holding falls into when its ticker has no bucket.
 *
 * Must match `UNCLASSIFIED` in backend/app/services/composition.py. A
 * layer of its own rather than an exclusion: this page's denominator is
 * every priced holding, and a 100% stack missing a slice is not 100%. */
export const UNCLASSIFIED = "unclassified";
