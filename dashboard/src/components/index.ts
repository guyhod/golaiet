import type { ComponentType } from "react";
import type { BodyProps } from "./Frame";
import { BarsBody } from "./bars";
import { RoadmapBody } from "./roadmap";
import { LevelsBody } from "./levels";
import { LineBody } from "./line";
import { ListBody } from "./list";
import { NumberBody } from "./number";
import { TableBody } from "./table";
import { TasksBody } from "./tasks";
import { TextBody } from "./text";

/** The component types this dashboard can draw, by the name the server gives them: one file for each, of the
 *  same name as the type's module under core/components. A type is added in both places, and tests on each
 *  side fail when the lists differ. */
export const TYPES: Record<string, ComponentType<BodyProps>> = {
  number: NumberBody, line: LineBody, bars: BarsBody, levels: LevelsBody, list: ListBody, table: TableBody, text: TextBody,
  roadmap: RoadmapBody, tasks: TasksBody,
};
