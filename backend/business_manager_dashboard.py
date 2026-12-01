"""Business Manager team dashboard, scoped to the authenticated manager."""

from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text

from backend.auth import business_manager_user
from backend.date_time import (
    IST,
    followup_schedule_marker_sql,
    followup_schedule_range_sql,
    timestamp_range_sql,
)
from backend.database import engine


router = APIRouter(
    prefix="/business-manager/dashboard",
    tags=["business-manager-dashboard"],
)


def _dashboard_period_bounds(
    period: str,
    today: date,
) -> tuple[datetime, datetime]:
    if period == "this_month":
        start = today.replace(day=1)
        end = (
            start.replace(year=start.year + 1, month=1)
            if start.month == 12
            else start.replace(month=start.month + 1)
        )
    elif period == "last_month":
        end = today.replace(day=1)
        start = (
            end.replace(year=end.year - 1, month=12)
            if end.month == 1
            else end.replace(month=end.month - 1)
        )
    elif period == "this_week":
        start = today - timedelta(days=today.weekday())
        end = start + timedelta(days=7)
    else:
        start = today.replace(month=1, day=1)
        end = start.replace(year=start.year + 1)
    return datetime.combine(start, time.min), datetime.combine(end, time.min)


_TEAM_MEMBERS = """
    SELECT assignment.sales_person_id AS user_id,
           person.first_name,
           person.last_name
    FROM public.business_manager_assignments AS assignment
    JOIN public.users AS person
      ON person.user_id = assignment.sales_person_id
    WHERE assignment.business_manager_id = :manager_id
      AND assignment.unassigned_at IS NULL
      AND person.user_type_id = 3
      AND person.status = 1
"""

_PERSON_LEADS = """
    SELECT DISTINCT ON (team.user_id, lead_assignment.lead_id)
           team.user_id,
           lead_assignment.lead_id,
           lead_assignment.id AS assignment_id,
           lead_assignment.assigned_at
    FROM team_members AS team
    JOIN public.lead_assignments AS lead_assignment
      ON lead_assignment.user_id = team.user_id
     AND lead_assignment.unassigned_at IS NULL
    JOIN public.leads AS lead
      ON lead.lead_id = lead_assignment.lead_id
    ORDER BY team.user_id, lead_assignment.lead_id,
             lead_assignment.assigned_at DESC NULLS LAST,
             lead_assignment.id DESC
"""

_TEAM_LEADS = """
    SELECT DISTINCT ON (lead_id) lead_id, assignment_id, assigned_at
    FROM person_leads
    ORDER BY lead_id, assigned_at DESC NULLS LAST, assignment_id DESC
"""

_LEAD_FACTS = """
    SELECT lead.lead_id,
           lead.assignment_id,
           lead.assigned_at,
           EXISTS (
               SELECT 1
               FROM public.sales AS sale
               WHERE sale.lead_id = lead.lead_id
           ) AS converted,
           EXISTS (
               SELECT 1
               FROM public.follow_ups AS followup
               JOIN public.follow_up_status AS followup_status
                 ON followup_status.follow_up_status_id = followup.f_status
               WHERE followup.f_lead_id = lead.lead_id
                 AND lower(followup_status.name) = 'completed'
           ) AS has_completed_followup,
           EXISTS (
               SELECT 1
               FROM public.follow_ups AS followup
               JOIN public.follow_up_status AS followup_status
                 ON followup_status.follow_up_status_id = followup.f_status
               WHERE followup.f_lead_id = lead.lead_id
                 AND lower(followup_status.name)
                     NOT IN ('completed', 'cancelled')
           ) AS has_open_followup
    FROM team_leads AS lead
"""


_SUMMARY_QUERY = text(
    f"""
    /* business_manager_dashboard_summary */
    WITH team_members AS ({_TEAM_MEMBERS}),
         person_leads AS ({_PERSON_LEADS}),
         team_leads AS ({_TEAM_LEADS}),
         lead_facts AS ({_LEAD_FACTS})
    SELECT (SELECT COUNT(*) FROM team_members) AS total_salespersons,
           COUNT(*) AS total_assigned_leads,
           COUNT(*) FILTER (
               WHERE {timestamp_range_sql("public.lead_assignments", "lead_facts.assignment_id", "lead_facts.assigned_at", "assigned_at")}
           ) AS new_leads,
           COUNT(*) FILTER (WHERE NOT lead_facts.converted) AS pending_leads,
           COUNT(*) FILTER (WHERE lead_facts.converted) AS converted_leads,
           COUNT(*) FILTER (
               WHERE NOT lead_facts.converted
                 AND lead_facts.has_open_followup
           ) AS in_progress_leads,
           COUNT(*) FILTER (
               WHERE NOT lead_facts.converted
                 AND NOT lead_facts.has_open_followup
                 AND lead_facts.has_completed_followup
           ) AS contacted_leads,
           COUNT(*) FILTER (
               WHERE NOT lead_facts.converted
                 AND NOT lead_facts.has_open_followup
                 AND NOT lead_facts.has_completed_followup
           ) AS not_converted_leads
    FROM lead_facts
    """
)

_SALESPERSON_QUERY = text(
    f"""
    /* business_manager_dashboard_salespersons */
    WITH team_members AS ({_TEAM_MEMBERS}),
         person_leads AS ({_PERSON_LEADS}),
         lead_facts AS (
             SELECT person_leads.user_id,
                    person_leads.lead_id,
                    EXISTS (
                        SELECT 1
                        FROM public.sales AS sale
                        WHERE sale.lead_id = person_leads.lead_id
                    ) AS converted
             FROM person_leads
         ),
         followup_counts AS (
             SELECT person_leads.user_id,
                    COUNT(DISTINCT followup.follow_id) AS followups
             FROM person_leads
             JOIN public.follow_ups AS followup
               ON followup.f_lead_id = person_leads.lead_id
             JOIN public.follow_up_status AS followup_status
               ON followup_status.follow_up_status_id = followup.f_status
             WHERE lower(followup_status.name)
                   NOT IN ('completed', 'cancelled')
             GROUP BY person_leads.user_id
         )
    SELECT team.user_id,
           team.first_name,
           team.last_name,
           COUNT(lead_facts.lead_id) AS total_assigned_leads,
           COUNT(lead_facts.lead_id) FILTER (
               WHERE NOT lead_facts.converted
           ) AS pending_leads,
           COUNT(lead_facts.lead_id) FILTER (
               WHERE lead_facts.converted
           ) AS converted_leads,
           COALESCE(followup_counts.followups, 0) AS followups
    FROM team_members AS team
    LEFT JOIN lead_facts ON lead_facts.user_id = team.user_id
    LEFT JOIN followup_counts ON followup_counts.user_id = team.user_id
    GROUP BY team.user_id, team.first_name, team.last_name,
             followup_counts.followups
    ORDER BY team.first_name, team.last_name, team.user_id
    """
)

_FOLLOWUP_STATS_QUERY = text(
    f"""
    /* business_manager_dashboard_followup_stats */
    WITH team_members AS ({_TEAM_MEMBERS}),
         person_leads AS ({_PERSON_LEADS}),
         team_leads AS ({_TEAM_LEADS})
    SELECT COUNT(*) FILTER (
               WHERE lower(status.name) NOT IN ('completed', 'cancelled')
                 AND lower(status.name) <> 'overdue'
          AND CASE WHEN {followup_schedule_marker_sql()}
              THEN EXTRACT(EPOCH FROM COALESCE(
                  followup.f_next_datetime,
                  followup.f_datetime
              )) >= :standardized_now_epoch
              ELSE COALESCE(followup.f_next_datetime,
                            followup.f_datetime) >= :now
          END
           ) AS pending,
           COUNT(*) FILTER (
               WHERE lower(status.name) NOT IN ('completed', 'cancelled')
                 AND (
                     lower(status.name) = 'overdue'
                     OR CASE WHEN {followup_schedule_marker_sql()}
                         THEN EXTRACT(EPOCH FROM COALESCE(
                             followup.f_next_datetime,
                             followup.f_datetime
                         )) < :standardized_now_epoch
                         ELSE COALESCE(followup.f_next_datetime,
                                       followup.f_datetime) < :now
                     END
                 )
           ) AS overdue,
           COUNT(*) FILTER (
               WHERE lower(status.name) = 'completed'
                 AND {timestamp_range_sql(
                     "public.follow_ups",
                     "followup.follow_id",
                     "followup.f_datetime",
                     "f_datetime",
                 )}
           ) AS completed,
           COUNT(*) FILTER (
               WHERE lower(status.name) NOT IN ('completed', 'cancelled')
                 AND {followup_schedule_range_sql(
                     "today_start",
                     "tomorrow_start",
                     "standardized_today_start_epoch",
                     "standardized_tomorrow_start_epoch",
                 )}
           ) AS today
    FROM team_leads AS lead
    JOIN public.follow_ups AS followup
      ON followup.f_lead_id = lead.lead_id
    JOIN public.follow_up_status AS status
      ON status.follow_up_status_id = followup.f_status
    """
)

_TODAY_FOLLOWUPS_QUERY = text(
    f"""
    /* business_manager_dashboard_today_followups */
    WITH team_members AS ({_TEAM_MEMBERS}),
         person_leads AS ({_PERSON_LEADS}),
         team_leads AS ({_TEAM_LEADS})
    SELECT followup.follow_id,
           followup.f_lead_id AS lead_id,
           COALESCE(NULLIF(BTRIM(lead.name), ''),
                    NULLIF(BTRIM(lead.company), ''),
                    'Unnamed lead') AS lead_name,
           followup_type.name AS followup_type,
           COALESCE(followup.f_next_datetime,
                    followup.f_datetime) AS scheduled_at,
           status.name AS status,
           CASE
               WHEN (
                   followup.f_next_datetime IS NOT NULL
                   AND EXISTS (
                       SELECT 1
                       FROM public.crm_timestamp_metadata AS timestamp_metadata
                       WHERE timestamp_metadata.entity_name = 'public.follow_ups'
                         AND timestamp_metadata.record_id = followup.follow_id::TEXT
                         AND timestamp_metadata.field_name = 'f_next_datetime'
                         AND timestamp_metadata.convention = 'utc-v1'
                   )
               ) OR (
                   followup.f_next_datetime IS NULL
                   AND EXISTS (
                       SELECT 1
                       FROM public.crm_timestamp_metadata AS timestamp_metadata
                       WHERE timestamp_metadata.entity_name = 'public.follow_ups'
                         AND timestamp_metadata.record_id = followup.follow_id::TEXT
                         AND timestamp_metadata.field_name = 'f_datetime'
                         AND timestamp_metadata.convention = 'utc-v1'
                   )
               )
               THEN jsonb_build_object('scheduled_at', 'utc-v1')
               ELSE '{{}}'::JSONB
           END AS timestamp_metadata,
           (
               lower(status.name) = 'overdue'
               OR CASE WHEN {followup_schedule_marker_sql()}
                   THEN EXTRACT(EPOCH FROM COALESCE(
                       followup.f_next_datetime,
                       followup.f_datetime
                   )) < :standardized_now_epoch
                   ELSE COALESCE(followup.f_next_datetime,
                                 followup.f_datetime) < :now
               END
           ) AS is_overdue,
           team_names.salesperson_id,
           team_names.salespersons
    FROM team_leads AS team_lead
    JOIN public.follow_ups AS followup
      ON followup.f_lead_id = team_lead.lead_id
    JOIN public.follow_up_status AS status
      ON status.follow_up_status_id = followup.f_status
    LEFT JOIN public.follow_up_types AS followup_type
      ON followup_type.follow_up_type_id = followup.f_type
    JOIN public.leads AS lead
      ON lead.lead_id = followup.f_lead_id
    LEFT JOIN LATERAL (
        SELECT MIN(team.user_id) AS salesperson_id,
               string_agg(DISTINCT concat_ws(' ', team.first_name,
                                             team.last_name), ', ')
                   AS salespersons
        FROM person_leads AS person_lead
        JOIN team_members AS team ON team.user_id = person_lead.user_id
        WHERE person_lead.lead_id = team_lead.lead_id
    ) AS team_names ON TRUE
    WHERE lower(status.name) NOT IN ('completed', 'cancelled')
      AND (
          CASE WHEN {followup_schedule_marker_sql()}
              THEN EXTRACT(EPOCH FROM COALESCE(
                  followup.f_next_datetime,
                  followup.f_datetime
              )) < :standardized_now_epoch
              ELSE COALESCE(followup.f_next_datetime,
                            followup.f_datetime) < :now
          END
          OR {followup_schedule_range_sql(
              "today_start",
              "tomorrow_start",
              "standardized_today_start_epoch",
              "standardized_tomorrow_start_epoch",
          )}
      )
    ORDER BY is_overdue DESC, scheduled_at ASC, followup.follow_id ASC
    LIMIT 8
    """
)

_TASKS_QUERY = text(
    f"""
    /* business_manager_dashboard_tasks */
    WITH team_members AS ({_TEAM_MEMBERS})
    SELECT task.task_id,
           task.title,
           task.description,
           task.status,
           task.created_at,
           task.completed_at,
           jsonb_strip_nulls(jsonb_build_object(
               'created_at',
               CASE WHEN EXISTS (
                   SELECT 1
                   FROM public.crm_timestamp_metadata AS timestamp_metadata
                   WHERE timestamp_metadata.entity_name = 'public.tasks'
                     AND timestamp_metadata.record_id = task.task_id::TEXT
                     AND timestamp_metadata.field_name = 'created_at'
                     AND timestamp_metadata.convention = 'utc-v1'
               ) THEN 'utc-v1' END,
               'completed_at',
               CASE WHEN EXISTS (
                   SELECT 1
                   FROM public.crm_timestamp_metadata AS timestamp_metadata
                   WHERE timestamp_metadata.entity_name = 'public.tasks'
                     AND timestamp_metadata.record_id = task.task_id::TEXT
                     AND timestamp_metadata.field_name = 'completed_at'
                     AND timestamp_metadata.convention = 'utc-v1'
               ) THEN 'utc-v1' END
           )) AS timestamp_metadata,
           task_type.name AS task_type_name,
           priority.name AS priority_name,
           assigned_names.salespersons
    FROM public.tasks AS task
    JOIN public.task_types AS task_type
      ON task_type.task_type_id = task.task_type
    JOIN public.priority AS priority
      ON priority.priority_id = task.priority
    LEFT JOIN LATERAL (
        SELECT string_agg(DISTINCT concat_ws(' ', team.first_name,
                                             team.last_name), ', ')
                   AS salespersons
        FROM jsonb_array_elements_text(task.assigned_to) AS assigned(user_id)
        JOIN team_members AS team
          ON team.user_id = assigned.user_id::integer
    ) AS assigned_names ON TRUE
    WHERE task.assigned_by = :manager_id
      AND EXISTS (
          SELECT 1
          FROM team_members AS team
          WHERE task.assigned_to @> jsonb_build_array(team.user_id)
      )
    ORDER BY task.status ASC, task.created_at DESC, task.task_id DESC
    LIMIT 6
    """
)

_ACTIVITIES_QUERY = text(
    f"""
    /* business_manager_dashboard_recent_activities */
    WITH team_members AS ({_TEAM_MEMBERS}),
         person_leads AS ({_PERSON_LEADS})
    SELECT activity.id,
           activity.activity_type,
           activity.description,
           activity.created_at,
           activity.timestamp_metadata,
           activity.lead_id,
           activity.task_id
    FROM (
        SELECT concat('lead-', notification.n_id) AS id,
               'lead_assigned' AS activity_type,
               concat(
                   'New lead assigned: ',
                   COALESCE(NULLIF(BTRIM(lead.name), ''),
                            NULLIF(BTRIM(lead.company), ''),
                            concat('Lead #', lead.lead_id))
               ) AS description,
               notification.created_datetime AS created_at,
               CASE WHEN EXISTS (
                   SELECT 1
                   FROM public.crm_timestamp_metadata AS timestamp_metadata
                   WHERE timestamp_metadata.entity_name = 'public.notification_table'
                     AND timestamp_metadata.record_id = notification.n_id::TEXT
                     AND timestamp_metadata.field_name = 'created_datetime'
                     AND timestamp_metadata.convention = 'utc-v1'
               ) THEN jsonb_build_object('created_at', 'utc-v1')
                 ELSE '{{}}'::JSONB END AS timestamp_metadata,
               notification.lead_id,
               NULL::integer AS task_id
        FROM public.notification_table AS notification
        JOIN public.leads AS lead
          ON lead.lead_id = notification.lead_id
        JOIN team_members AS team
          ON team.user_id = notification.sales_person_id
        WHERE notification.type = 1
          AND notification.created_datetime >= :recent_since
          AND notification.created_datetime <= :now
          AND EXISTS (
              SELECT 1
              FROM person_leads
              WHERE person_leads.user_id = team.user_id
                AND person_leads.lead_id = lead.lead_id
          )

        UNION ALL

        SELECT concat('followup-reminder-', notification.n_id) AS id,
               'followup_reminder' AS activity_type,
               concat('Follow-up reminder: ',
                      COALESCE(NULLIF(BTRIM(lead.name), ''),
                               NULLIF(BTRIM(lead.company), ''),
                               concat('Lead #', lead.lead_id))
               ) AS description,
               notification.created_datetime AS created_at,
               CASE WHEN EXISTS (
                   SELECT 1
                   FROM public.crm_timestamp_metadata AS timestamp_metadata
                   WHERE timestamp_metadata.entity_name = 'public.notification_table'
                     AND timestamp_metadata.record_id = notification.n_id::TEXT
                     AND timestamp_metadata.field_name = 'created_datetime'
                     AND timestamp_metadata.convention = 'utc-v1'
               ) THEN jsonb_build_object('created_at', 'utc-v1')
                 ELSE '{{}}'::JSONB END AS timestamp_metadata,
               followup.f_lead_id AS lead_id,
               NULL::integer AS task_id
        FROM public.notification_table AS notification
        JOIN public.follow_ups AS followup
          ON followup.follow_id = notification.follow_up_id
        JOIN public.leads AS lead
          ON lead.lead_id = followup.f_lead_id
        JOIN team_members AS team
          ON team.user_id = notification.sales_person_id
        WHERE notification.type = 2
          AND notification.created_datetime >= :recent_since
          AND notification.created_datetime <= :now
          AND EXISTS (
              SELECT 1
              FROM person_leads
              WHERE person_leads.user_id = team.user_id
                AND person_leads.lead_id = followup.f_lead_id
          )

        UNION ALL

        SELECT concat('task-assigned-', notification.n_id) AS id,
               'task_assigned' AS activity_type,
               concat('Task assigned: ', task.title) AS description,
               notification.created_datetime AS created_at,
               CASE WHEN EXISTS (
                   SELECT 1
                   FROM public.crm_timestamp_metadata AS timestamp_metadata
                   WHERE timestamp_metadata.entity_name = 'public.notification_table'
                     AND timestamp_metadata.record_id = notification.n_id::TEXT
                     AND timestamp_metadata.field_name = 'created_datetime'
                     AND timestamp_metadata.convention = 'utc-v1'
               ) THEN jsonb_build_object('created_at', 'utc-v1')
                 ELSE '{{}}'::JSONB END AS timestamp_metadata,
               NULL::integer AS lead_id,
               task.task_id
        FROM public.notification_table AS notification
        JOIN public.tasks AS task
          ON task.task_id = notification.task_id
        JOIN team_members AS team
          ON team.user_id = notification.sales_person_id
        WHERE notification.type = 3
          AND notification.created_datetime >= :recent_since
          AND notification.created_datetime <= :now
          AND task.assigned_by = :manager_id
          AND task.assigned_to @> jsonb_build_array(team.user_id)

        UNION ALL

        SELECT concat('task-completed-', task.task_id) AS id,
               'task_completed' AS activity_type,
               concat('Task completed: ', task.title) AS description,
               task.completed_at AS created_at,
               CASE WHEN EXISTS (
                   SELECT 1
                   FROM public.crm_timestamp_metadata AS timestamp_metadata
                   WHERE timestamp_metadata.entity_name = 'public.tasks'
                     AND timestamp_metadata.record_id = task.task_id::TEXT
                     AND timestamp_metadata.field_name = 'completed_at'
                     AND timestamp_metadata.convention = 'utc-v1'
               ) THEN jsonb_build_object('created_at', 'utc-v1')
                 ELSE '{{}}'::JSONB END AS timestamp_metadata,
               NULL::integer AS lead_id,
               task.task_id
        FROM public.tasks AS task
        WHERE task.status = 1
          AND task.completed_at IS NOT NULL
          AND task.completed_at >= :recent_since
          AND task.completed_at <= :now
          AND task.assigned_by = :manager_id
          AND EXISTS (
              SELECT 1
              FROM team_members AS team
              WHERE task.assigned_to @> jsonb_build_array(team.user_id)
          )
    ) AS activity
    ORDER BY activity.created_at DESC
    LIMIT 8
    """
)


@router.get("")
def business_manager_dashboard(
    user: dict[str, Any] = Depends(business_manager_user),
    period: str = Query(
        default="this_month",
        pattern="^(this_month|last_month|this_week|this_year)$",
    ),
) -> dict[str, Any]:
    """Return dashboard records for this manager's active team only."""
    legacy_now = datetime.now().replace(microsecond=0)
    ist_today = datetime.now(IST).date()
    legacy_today = legacy_now.date()
    start_date, end_date = _dashboard_period_bounds(period, legacy_today)
    standardized_start, standardized_end = _dashboard_period_bounds(
        period,
        ist_today,
    )
    standardized_today_start = datetime.combine(
        ist_today,
        time.min,
        tzinfo=IST,
    ).astimezone(timezone.utc)
    standardized_tomorrow_start = datetime.combine(
        ist_today + timedelta(days=1),
        time.min,
        tzinfo=IST,
    ).astimezone(timezone.utc)
    utc_now = datetime.now(timezone.utc)
    recent_since = legacy_now - timedelta(days=30)
    parameters = {
        "manager_id": int(user["user_id"]),
        "start_date": start_date,
        "end_date": end_date,
        "standardized_start_epoch": (
            standardized_start.replace(tzinfo=IST)
            .astimezone(timezone.utc)
            .timestamp()
        ),
        "standardized_end_epoch": (
            standardized_end.replace(tzinfo=IST)
            .astimezone(timezone.utc)
            .timestamp()
        ),
        "now": legacy_now,
        "standardized_now_epoch": utc_now.timestamp(),
        "recent_since": recent_since,
        "today_start": datetime.combine(legacy_today, time.min),
        "tomorrow_start": datetime.combine(
            legacy_today + timedelta(days=1),
            time.min,
        ),
        "standardized_today_start_epoch": standardized_today_start.timestamp(),
        "standardized_tomorrow_start_epoch":
            standardized_tomorrow_start.timestamp(),
    }

    with engine.connect() as connection:
        summary = connection.execute(
            _SUMMARY_QUERY, parameters
        ).mappings().one()
        salespersons = connection.execute(
            _SALESPERSON_QUERY, parameters
        ).mappings().all()
        followup_stats = connection.execute(
            _FOLLOWUP_STATS_QUERY, parameters
        ).mappings().one()
        today_followups = connection.execute(
            _TODAY_FOLLOWUPS_QUERY, parameters
        ).mappings().all()
        tasks = connection.execute(
            _TASKS_QUERY, parameters
        ).mappings().all()
        activities = connection.execute(
            _ACTIVITIES_QUERY, parameters
        ).mappings().all()

    total_leads = int(summary["total_assigned_leads"] or 0)
    pipeline = [
        ("Contacted", int(summary["contacted_leads"] or 0)),
        ("In Progress", int(summary["in_progress_leads"] or 0)),
        ("Converted", int(summary["converted_leads"] or 0)),
        ("Lost / Not Converted", int(summary["not_converted_leads"] or 0)),
    ]
    return {
        "manager": {
            "first_name": user["first_name"],
            "last_name": user.get("last_name"),
        },
        "period": period,
        "summary": {
            "total_salespersons": int(summary["total_salespersons"] or 0),
            "total_assigned_leads": total_leads,
            "new_leads": int(summary["new_leads"] or 0),
            "pending_leads": int(summary["pending_leads"] or 0),
            "converted_leads": int(summary["converted_leads"] or 0),
        },
        "pipeline": [
            {
                "label": label,
                "count": count,
                "percentage": round(count * 100 / total_leads, 1)
                if total_leads
                else 0,
            }
            for label, count in pipeline
        ],
        "pipeline_basis": "followup_records_and_linked_sales",
        "salespersons": [dict(row) for row in salespersons],
        "followups": {
            "pending": int(followup_stats["pending"] or 0),
            "overdue": int(followup_stats["overdue"] or 0),
            "completed": int(followup_stats["completed"] or 0),
            "today_count": int(followup_stats["today"] or 0),
            "completed_period_basis": "scheduled_date",
            "today": [dict(row) for row in today_followups],
        },
        "tasks": [dict(row) for row in tasks],
        "recent_activities": [dict(row) for row in activities],
    }
