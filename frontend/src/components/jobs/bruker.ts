import { downloadZip } from "client-zip";

// Read only the scan root. In particular, leave processed images in pdata on disk.
function readFile(folder: FileSystemDirectoryEntry, name: string) {
  return new Promise<File | null>((resolve, reject) => {
    folder.getFile(name, {}, (entry) => (entry as FileSystemFileEntry).file(resolve, reject), (error) => {
      if (error.name === "NotFoundError") resolve(null);
      else reject(error);
    });
  });
}

export async function brukerZip(folder: FileSystemDirectoryEntry): Promise<File> {
  const [acqp, method, fid, traj] = await Promise.all(
    ["acqp", "method", "fid", "traj"].map((name) => readFile(folder, name)),
  );
  const raw = fid ?? (await readFile(folder, "rawdata.job0"));
  if (!acqp || !method || !raw) {
    throw new Error("Choose one Bruker scan folder containing acqp, method and fid or rawdata.job0.");
  }
  const files = [acqp, method, raw];
  if (traj) files.push(traj);
  const zip = await downloadZip(files).blob();
  return new File([zip], folder.name + ".zip", { type: "application/zip" });
}
