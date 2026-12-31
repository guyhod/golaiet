import { useState } from "react";
import { formatDay, tickTask } from "../api";
import { readAgain } from "../polled";
import { directionOf } from "./option";
import { Name, type BodyProps } from "./Frame";

type Task = { id: number | null; slug: string | null; task: string; name: string; done: boolean; due: string | null; late: boolean };

/** A task list: what is open, then what was done, ticked. A click on a mark ticks a task or opens it
 *  again; it stands in its new state until the list is read again, and goes back with a sentence when it was not saved.
 *  The title's language decides which side the marks stand on, the same side for every task whatever its language. */
export function TasksBody({ component, open, pointed }: BodyProps) {
  const { open: todo, done, done_in_all } = component.data as { open: Task[]; done: Task[]; done_in_all: number };
  // What was clicked and is not in the list yet, by the task's entry. A tick makes a new entry, so an old id never comes back.
  const [clicked, setClicked] = useState<Record<number, boolean>>({});
  const [problem, setProblem] = useState<string | null>(null);
  const tick = async (id: number, to: boolean) => {
    setProblem(null);
    setClicked((all) => ({ ...all, [id]: to }));
    try {
      await tickTask(component.slug, id, to);
    } catch (failure) {
      setClicked(({ [id]: _, ...rest }) => rest);
      setProblem(failure instanceof Error ? failure.message : String(failure));
    }
    readAgain();
  };
  return (
    <>
      {problem && <p className="small" role="alert">Not saved: {problem}</p>}
      {!todo.length && <p className="muted small">Nothing left to do.</p>}
      <ul className="rows tasks" dir={directionOf(component.title)}>
        {[...todo, ...done].map((task, place) => {
          const { id } = task;
          const waiting = id !== null && id in clicked;
          const ticked = waiting ? clicked[id] : task.done;
          return (
          <li key={id ?? place} className={ticked ? "done" : ""}
            aria-current={(task.id !== null && pointed.observation === task.id) || (task.slug && pointed.tracker === task.slug) ? "true" : undefined}>
            {id === null
              ? <span className="tick" role="img" aria-label={ticked ? "done" : "to do"}>{ticked ? "✓" : ""}</span>
              : <button className="ticks" role="checkbox" aria-checked={ticked} aria-label={task.task} disabled={waiting} onClick={() => tick(id, !ticked)}>
                  <span className="tick">{ticked ? "✓" : ""}</span>
                </button>}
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
          );
        })}
      </ul>
      {done_in_all > done.length && <p className="muted small">{done_in_all - done.length} more done</p>}
    </>
  );
}
