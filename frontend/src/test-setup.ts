import "@testing-library/jest-dom/vitest";
import { configure } from "@testing-library/react";

// Lazy-loaded pages in Vitest jsdom can take >1000ms under parallel worker load.
configure({ asyncUtilTimeout: 4000 });
