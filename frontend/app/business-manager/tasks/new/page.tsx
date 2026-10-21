import TaskForm from "../TaskForm";

export default function NewBusinessManagerTask() {
  return <section className="staff-content"><div className="staff-page-heading"><div><span className="staff-kicker">Team operations</span><h2>Create Task</h2><p>Assign a task to one or more Sales Persons in your team.</p></div></div><TaskForm mode="create" /></section>;
}
