import { sha256Base64, sha256Hex } from "../../utils/sha256";

describe("sha256", () => {
  test("hashes UTF-8 text", () => {
    expect(sha256Hex("abc")).toBe(
      "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    );
    expect(sha256Hex("citta")).toBe(
      "4a3c3723c23b638ae8085c73e35e460f1ff49d6551f3417c8d6aa32f87ba77d0"
    );
  });

  test("hashes base64 bytes", () => {
    expect(sha256Base64("YWJj")).toBe(
      "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    );
  });
});
