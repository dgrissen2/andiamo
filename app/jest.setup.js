// Jest setup — mocks for React Native / Expo modules

// FileSystem mock with bytes tracking (B.3 spec)
// Variables must be prefixed with "mock" to be accessible inside jest.mock()
const mockFsStore = {};
let mockTotalBytesWritten = 0;

const mockFileSystemModule = {
  documentDirectory: "file:///mock/documents/",
  cacheDirectory: "file:///mock/cache/",
  readAsStringAsync: jest.fn(async (uri, options = {}) => {
    if (mockFsStore[uri] !== undefined) {
      if (options.encoding === "base64") {
        return Buffer.from(mockFsStore[uri], "utf8").toString("base64");
      }
      return mockFsStore[uri];
    }
    throw new Error(`File not found: ${uri}`);
  }),
  writeAsStringAsync: jest.fn(async (uri, content) => {
    mockFsStore[uri] = content;
    mockTotalBytesWritten += content.length;
  }),
  deleteAsync: jest.fn(async (uri) => {
    delete mockFsStore[uri];
  }),
  moveAsync: jest.fn(async ({ from, to }) => {
    if (mockFsStore[from] !== undefined) {
      mockFsStore[to] = mockFsStore[from];
      delete mockFsStore[from];
    }
  }),
  downloadAsync: jest.fn(async (url, uri) => {
    mockFsStore[uri] = `downloaded:${url}`;
    mockTotalBytesWritten += mockFsStore[uri].length;
    return { status: 200, uri };
  }),
  readDirectoryAsync: jest.fn(async (dir) => {
    const prefix = dir.endsWith("/") ? dir : dir + "/";
    return Object.keys(mockFsStore)
      .filter((k) => k.startsWith(prefix))
      .map((k) => k.slice(prefix.length))
      .filter((k) => !k.includes("/"));
  }),
  getInfoAsync: jest.fn(async (uri) => ({
    exists: mockFsStore[uri] !== undefined,
    size: mockFsStore[uri] ? mockFsStore[uri].length : 0,
    isDirectory: false,
  })),
  makeDirectoryAsync: jest.fn(async () => {}),
  EncodingType: { UTF8: "utf8", Base64: "base64" },
  __getStore: () => mockFsStore,
  __getTotalBytesWritten: () => mockTotalBytesWritten,
  __reset: () => {
    Object.keys(mockFsStore).forEach((k) => delete mockFsStore[k]);
    mockTotalBytesWritten = 0;
    mockFileSystemModule.downloadAsync.mockClear();
  },
};

jest.mock("expo-file-system", () => mockFileSystemModule);
jest.mock("expo-file-system/legacy", () => mockFileSystemModule);

// AsyncStorage mock
jest.mock("@react-native-async-storage/async-storage", () => {
  const mockStore = {};
  return {
    getItem: jest.fn(async (key) => mockStore[key] || null),
    setItem: jest.fn(async (key, value) => {
      mockStore[key] = value;
    }),
    removeItem: jest.fn(async (key) => {
      delete mockStore[key];
    }),
    clear: jest.fn(async () => {
      Object.keys(mockStore).forEach((k) => delete mockStore[k]);
    }),
  };
});

// SecureStore mock
jest.mock("expo-secure-store", () => ({
  getItemAsync: jest.fn(async () => null),
  setItemAsync: jest.fn(async () => {}),
  deleteItemAsync: jest.fn(async () => {}),
}));
