import { downloadZip } from "client-zip";

const scanFiles = ["acqp", "method", "fid", "rawdata.job0", "traj"];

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
  const files = await Promise.all(scanFiles.map((name) => readFile(folder, name)));
  const [acqp, method, fid, raw] = files;
  if (!acqp || !method || !(fid || raw)) {
    throw new Error("Choose one Bruker scan folder containing acqp, method and fid or rawdata.job0.");
  }
  const zip = await downloadZip(files.filter((file) => file !== null)).blob();
  return new File([zip], folder.name + ".zip", { type: "application/zip" });
}
