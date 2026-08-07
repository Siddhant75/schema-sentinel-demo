select
  orders.order_id,
  identity_map.customer_id,
  orders.order_total
from {{ source('postgres', 'raw_orders') }} as orders
join {{ source('postgres', 'customer_identity_map') }} as identity_map
  on orders.shopper_id = identity_map.shopper_id
