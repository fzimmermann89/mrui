export async function downloadZenodoFile(link: string, signal: AbortSignal): Promise<File> {
  const match = /^https:\/\/zenodo\.org\/records\/(\d+)\/files\/([^/?#]+)(?:\?download=1)?$/.exec(link.trim());
  const invalid = new Error("Use a public Zenodo file link ending in .h5, .ismrmrd, .mr2, .mrd, .dat or .zip.");
  if (!match) throw invalid;

  let name: string;
  try {
    name = decodeURIComponent(match[2]);
  } catch {
    throw invalid;
  }
  if (!/^[^/\\\p{Cc}]+\.(h5|ismrmrd|mr2|mrd|dat|zip)$/iu.test(name)) throw invalid;

  // Zenodo's file API allows cross-origin downloads from the browser.
  const url = `https://zenodo.org/api/records/${match[1]}/files/${encodeURIComponent(name)}/content`;
  try {
    const response = await fetch(url, { credentials: "omit", redirect: "error", signal });
    if (!response.ok) throw new Error();
    return new File([await response.blob()], name);
  } catch {
    throw new Error("Could not download this file from Zenodo. Check the link or upload it manually.");
  }
}
