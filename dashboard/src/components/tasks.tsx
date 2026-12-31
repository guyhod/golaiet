import { formatDay } from "../api";
import { directionOf } from "./option";
import { Name, type BodyProps } from "./Frame";

type Task = { id: number | null; slug: string | null; task: string; name: string; done: boolean; due: string | null; late: boolean };

/** A task list: what is open, then what was done, ticked. The marks are not buttons: a task is ticked by telling Golaiet.
 *  The title's language decides which side the marks stand on, the same side for every task whatever its language. */
export function TasksBody({ component, open, pointed }: BodyProps) {
  const { open: todo, done, done_in_all } = component.data as { open: Task[]; done: Task[]; done_in_all: number };
  return (
    <>
      {!todo.length && <p className="muted small">Nothing left to do.</p>}
      <ul className="rows tasks" dir={directionOf(component.title)}>
        {[...todo, ...done].map((task, place) => (
          <li key={task.id ?? place} className={task.done ? "done" : ""}
            aria-current={(task.id !== null && pointed.observation === task.id) || (task.slug && pointed.tracker === task.slug) ? "true" : undefined}>
            <span className="tick" role="img" aria-label={task.done ? "done" : "to do"}>{task.done ? "✓" : ""}</span>
            <div>
              <Name onOpen={open(task.slug)}>{task.task}</Name>
              {(task.due || task.name) && (
                <div className="muted small parts">
                  {task.due && <span className={task.late ? "late" : ""}>{task.late ? "late: " : ""}{formatDay(task.due)}</span>}
                  {task.name && <span dir="auto">{task.name}</span>}
                </div>
              )}
            </div>
          </li>
        ))}
      </ul>
      {done_in_all > done.length && <p className="muted small">{done_in_all - done.length} more done</p>}
    </>
  );
}
