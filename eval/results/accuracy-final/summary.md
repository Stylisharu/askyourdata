# AskYourData evaluation

Model: claude-haiku-5-5; runs: 1500

## Execution accuracy (%; strict = exact result set, lenient = extra columns allowed)

| config | easy | medium | hard | all (strict) | all (lenient) |
|---|---|---|---|---|---|
| schema_only | 93.3 ± 1.6 | 70.0 ± 5.0 | 33.3 ± 2.3 | **69.0** ± 2.0 | 79.7 ± 3.2 |
| schema_plus | 91.4 ± 2.9 | 55.0 ± 2.5 | 21.3 ± 2.3 | **59.3** ± 0.6 | 72.3 ± 0.6 |
| few_shot | 96.2 ± 1.6 | 66.7 ± 3.8 | 28.0 ± 4.0 | **67.3** ± 0.6 | 84.0 |
| self_correct | 97.1 | 70.0 ± 2.5 | 36.0 ± 4.0 | **71.0** ± 2.0 | 87.7 ± 0.6 |
| raw_schema | 92.4 ± 1.6 | 65.0 ± 5.0 | 18.7 ± 6.1 | **63.0** ± 3.0 | 73.3 ± 3.5 |

## Behaviour, latency and cost (per question)

| config | ran OK % | blocked/DB error % | self-corrected % | p50 ms | p95 ms | LLM ms | DB ms | tokens in/out | cost USD |
|---|---|---|---|---|---|---|---|---|---|
| schema_only | 89.0 | 11.0 | 0 | 1338 | 3497 | 1640 | 47.3 | 1539/329 | 0.000319 |
| schema_plus | 86.3 | 13.7 | 0 | 1747 | 3612 | 1846 | 46.1 | 4012/374 | 0.000588 |
| few_shot | 91.3 | 8.7 | 0 | 1027 | 3530 | 1420 | 52.0 | 4550/272 | 0.000591 |
| self_correct | 95.0 | 5.0 | 9.7 | 1051 | 9932 | 1934 | 58.7 | 5334/390 | 0.000729 |
| raw_schema | 83.0 | 17.0 | 0 | 1745 | 3599 | 1908 | 53.7 | 1104/393 | 0.000307 |

## Failures (repeat 0)

### schema_only (31)
- **E15** Which state has the most sellers? — extra columns only
- **E28** How many reviews include a written comment? — wrong result (1 rows vs 1 expected)
- **H01** For each product category, what is the average review score of orders containing that category? Only include categories with at least 30 such orders, best first. — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H04** What was the month-over-month percentage growth in product revenue for each month of 2018? — Query rejected by safety check: empty query
- **H06** Show cumulative product revenue by month through 2017. — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H08** Which 5 product categories grew their revenue the most (in BRL) from January-August 2017 to January-August 2018? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H09** For each customer state with at least 100 delivered orders, what percentage of delivered orders arrived late? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H10** Which 5 sellers have the lowest average review score among sellers with at least 30 reviewed orders? — extra columns only
- **H11** For customers who ordered more than once, what is the average number of days between their first and second order? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 11.
- **H13** For each month of 2018, show the number of orders and the average review score of those orders. — wrong result (10 rows vs 10 expected)
- **H14** Who are our 10 most valuable customers by total amount paid? — extra columns only
- **H15** Which 5 product categories have the highest freight cost as a percentage of item price? — extra columns only
- **H16** Show monthly product revenue in 2018 for the seller with the highest total revenue overall. — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H17** How many orders have total payments that differ from their item prices plus freight by more than 1 BRL? — wrong result (1 rows vs 1 expected)
- **H18** How many distinct customers bought from us in January-August 2017 versus January-August 2018, and what is the percentage change? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H19** What is the average review score for orders delivered on time, 1-7 days late, and more than 7 days late? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H20** In which 5 customer states do the largest share of credit card payments use more than one installment? — extra columns only
- **H22** What percentage of revenue in 2018 came from repeat customers (customers who had already ordered before)? — Query rejected by safety check: empty query
- **H25** What fraction of orders in each month of 2018 received a 1 or 2 star review, in percent? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **M01** What was our product revenue in each year? — wrong result (3 rows vs 3 expected)
- **M09** Which customer state has the highest average review score? — extra columns only
- **M16** Which payment type brings in the most money? — extra columns only
- **M17** Which month of 2017 had the highest product revenue? — wrong result (1 rows vs 1 expected)
- **M26** What is the average review score for orders delivered on time compared with orders delivered late? — wrong result (2 rows vs 2 expected)
- **M27** Which product category has the heaviest products on average? — extra columns only
- **M29** How many orders were placed in each quarter of 2017? — wrong result (4 rows vs 4 expected)
- **M30** Which 10 products sold the most units? — extra columns only
- **M31** What share of total payment value does each payment type account for, in percent? — extra columns only
- **M33** Which 5 sellers based in SP state made the most product revenue? — extra columns only
- **M34** How many reviews did we receive in each month of 2018? — wrong result (8 rows vs 8 expected)
- **M36** What is the busiest hour of the day for placing orders? — extra columns only

### schema_plus (41)
- **E15** Which state has the most sellers? — extra columns only
- **E28** How many reviews include a written comment? — wrong result (1 rows vs 1 expected)
- **H01** For each product category, what is the average review score of orders containing that category? Only include categories with at least 30 such orders, best first. — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H04** What was the month-over-month percentage growth in product revenue for each month of 2018? — Query rejected by safety check: empty query
- **H06** Show cumulative product revenue by month through 2017. — extra columns only
- **H07** How did product revenue last month compare with the same month a year earlier? Show both amounts. — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H08** Which 5 product categories grew their revenue the most (in BRL) from January-August 2017 to January-August 2018? — Query rejected by safety check: empty query
- **H09** For each customer state with at least 100 delivered orders, what percentage of delivered orders arrived late? — extra columns only
- **H10** Which 5 sellers have the lowest average review score among sellers with at least 30 reviewed orders? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H11** For customers who ordered more than once, what is the average number of days between their first and second order? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H13** For each month of 2018, show the number of orders and the average review score of those orders. — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H14** Who are our 10 most valuable customers by total amount paid? — extra columns only
- **H15** Which 5 product categories have the highest freight cost as a percentage of item price? — extra columns only
- **H16** Show monthly product revenue in 2018 for the seller with the highest total revenue overall. — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H17** How many orders have total payments that differ from their item prices plus freight by more than 1 BRL? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H18** How many distinct customers bought from us in January-August 2017 versus January-August 2018, and what is the percentage change? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H19** What is the average review score for orders delivered on time, 1-7 days late, and more than 7 days late? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H20** In which 5 customer states do the largest share of credit card payments use more than one installment? — extra columns only
- **H21** For each product category, which product sold the most units? Show the category, product id and units. — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H22** What percentage of revenue in 2018 came from repeat customers (customers who had already ordered before)? — Query rejected by safety check: empty query
- **H24** What is the average delivery time in days for each seller state, for delivered orders, slowest first? — wrong result (22 rows vs 22 expected)
- **H25** What fraction of orders in each month of 2018 received a 1 or 2 star review, in percent? — Query rejected by safety check: empty query
- **M01** What was our product revenue in each year? — wrong result (3 rows vs 3 expected)
- **M02** How many orders did we get each month in 2018? — wrong result (10 rows vs 10 expected)
- **M03** Which 5 product categories have sold the most units? — wrong result (5 rows vs 5 expected)
- **M04** Which 5 product categories brought in the most revenue last quarter? — wrong result (5 rows vs 5 expected)
- **M06** What is our product revenue by customer state? — wrong result (27 rows vs 27 expected)
- **M09** Which customer state has the highest average review score? — extra columns only
- **M13** Which 5 sellers received the most orders? — extra columns only
- **M15** How many units of each product category were sold in August 2018? — wrong result (66 rows vs 65 expected)
- **M16** Which payment type brings in the most money? — extra columns only
- **M17** Which month of 2017 had the highest product revenue? — wrong result (1 rows vs 1 expected)
- **M20** What is the average freight charge per item for each seller state? — extra columns only
- **M26** What is the average review score for orders delivered on time compared with orders delivered late? — wrong result (2 rows vs 2 expected)
- **M27** Which product category has the heaviest products on average? — extra columns only
- **M29** How many orders were placed in each quarter of 2017? — wrong result (4 rows vs 4 expected)
- **M30** Which 10 products sold the most units? — wrong result (10 rows vs 10 expected)
- **M31** What share of total payment value does each payment type account for, in percent? — extra columns only
- **M33** Which 5 sellers based in SP state made the most product revenue? — extra columns only
- **M34** How many reviews did we receive in each month of 2018? — wrong result (8 rows vs 8 expected)
- **M36** What is the busiest hour of the day for placing orders? — extra columns only

### few_shot (33)
- **E15** Which state has the most sellers? — extra columns only
- **E35** Which 10 sellers generated the most product revenue? — extra columns only
- **H01** For each product category, what is the average review score of orders containing that category? Only include categories with at least 30 such orders, best first. — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H04** What was the month-over-month percentage growth in product revenue for each month of 2018? — Query rejected by safety check: could not parse SQL: Error tokenizing '2017-12-01'
- **H06** Show cumulative product revenue by month through 2017. — extra columns only
- **H07** How did product revenue last month compare with the same month a year earlier? Show both amounts. — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H08** Which 5 product categories grew their revenue the most (in BRL) from January-August 2017 to January-August 2018? — Query rejected by safety check: empty query
- **H09** For each customer state with at least 100 delivered orders, what percentage of delivered orders arrived late? — extra columns only
- **H10** Which 5 sellers have the lowest average review score among sellers with at least 30 reviewed orders? — extra columns only
- **H11** For customers who ordered more than once, what is the average number of days between their first and second order? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H14** Who are our 10 most valuable customers by total amount paid? — extra columns only
- **H16** Show monthly product revenue in 2018 for the seller with the highest total revenue overall. — extra columns only
- **H17** How many orders have total payments that differ from their item prices plus freight by more than 1 BRL? — wrong result (1 rows vs 1 expected)
- **H18** How many distinct customers bought from us in January-August 2017 versus January-August 2018, and what is the percentage change? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H19** What is the average review score for orders delivered on time, 1-7 days late, and more than 7 days late? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H20** In which 5 customer states do the largest share of credit card payments use more than one installment? — extra columns only
- **H21** For each product category, which product sold the most units? Show the category, product id and units. — wrong result (74 rows vs 73 expected)
- **H22** What percentage of revenue in 2018 came from repeat customers (customers who had already ordered before)? — Query rejected by safety check: empty query
- **H23** Which sellers sold products in more than 3 different categories? List them with the number of categories. — extra columns only
- **H24** What is the average delivery time in days for each seller state, for delivered orders, slowest first? — wrong result (22 rows vs 22 expected)
- **H25** What fraction of orders in each month of 2018 received a 1 or 2 star review, in percent? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **M09** Which customer state has the highest average review score? — extra columns only
- **M14** What is the average item price in each product category? Show English category names, most expensive first. — wrong result (74 rows vs 73 expected)
- **M15** How many units of each product category were sold in August 2018? — wrong result (66 rows vs 65 expected)
- **M16** Which payment type brings in the most money? — extra columns only
- **M17** Which month of 2017 had the highest product revenue? — extra columns only
- **M19** How many orders were placed on each day of the week (0 = Sunday through 6 = Saturday)? — extra columns only
- **M26** What is the average review score for orders delivered on time compared with orders delivered late? — wrong result (2 rows vs 2 expected)
- **M27** Which product category has the heaviest products on average? — extra columns only
- **M29** How many orders were placed in each quarter of 2017? — wrong result (4 rows vs 4 expected)
- **M30** Which 10 products sold the most units? — extra columns only
- **M31** What share of total payment value does each payment type account for, in percent? — extra columns only
- **M36** What is the busiest hour of the day for placing orders? — extra columns only

### self_correct (27)
- **E15** Which state has the most sellers? — extra columns only
- **H01** For each product category, what is the average review score of orders containing that category? Only include categories with at least 30 such orders, best first. — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H04** What was the month-over-month percentage growth in product revenue for each month of 2018? — extra columns only
- **H06** Show cumulative product revenue by month through 2017. — extra columns only
- **H08** Which 5 product categories grew their revenue the most (in BRL) from January-August 2017 to January-August 2018? — Query rejected by safety check: empty query
- **H09** For each customer state with at least 100 delivered orders, what percentage of delivered orders arrived late? — extra columns only
- **H10** Which 5 sellers have the lowest average review score among sellers with at least 30 reviewed orders? — extra columns only
- **H13** For each month of 2018, show the number of orders and the average review score of those orders. — wrong result (10 rows vs 10 expected)
- **H14** Who are our 10 most valuable customers by total amount paid? — extra columns only
- **H17** How many orders have total payments that differ from their item prices plus freight by more than 1 BRL? — wrong result (1 rows vs 1 expected)
- **H18** How many distinct customers bought from us in January-August 2017 versus January-August 2018, and what is the percentage change? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H19** What is the average review score for orders delivered on time, 1-7 days late, and more than 7 days late? — wrong result (3 rows vs 3 expected)
- **H20** In which 5 customer states do the largest share of credit card payments use more than one installment? — extra columns only
- **H22** What percentage of revenue in 2018 came from repeat customers (customers who had already ordered before)? — Query rejected by safety check: empty query
- **H24** What is the average delivery time in days for each seller state, for delivered orders, slowest first? — wrong result (22 rows vs 22 expected)
- **H25** What fraction of orders in each month of 2018 received a 1 or 2 star review, in percent? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **M09** Which customer state has the highest average review score? — extra columns only
- **M14** What is the average item price in each product category? Show English category names, most expensive first. — wrong result (74 rows vs 73 expected)
- **M15** How many units of each product category were sold in August 2018? — wrong result (66 rows vs 65 expected)
- **M16** Which payment type brings in the most money? — extra columns only
- **M17** Which month of 2017 had the highest product revenue? — extra columns only
- **M26** What is the average review score for orders delivered on time compared with orders delivered late? — extra columns only
- **M27** Which product category has the heaviest products on average? — extra columns only
- **M29** How many orders were placed in each quarter of 2017? — wrong result (4 rows vs 4 expected)
- **M30** Which 10 products sold the most units? — extra columns only
- **M31** What share of total payment value does each payment type account for, in percent? — extra columns only
- **M36** What is the busiest hour of the day for placing orders? — extra columns only

### raw_schema (37)
- **E05** How many different customers have bought from us? — wrong result (1 rows vs 1 expected)
- **E15** Which state has the most sellers? — extra columns only
- **E28** How many reviews include a written comment? — wrong result (1 rows vs 1 expected)
- **H01** For each product category, what is the average review score of orders containing that category? Only include categories with at least 30 such orders, best first. — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H03** How many new customers made their first purchase in each month of 2018? — wrong result (10 rows vs 10 expected)
- **H04** What was the month-over-month percentage growth in product revenue for each month of 2018? — Query rejected by safety check: empty query
- **H06** Show cumulative product revenue by month through 2017. — Query rejected by safety check: could not parse SQL: Error tokenizing 'r_id
- **H07** How did product revenue last month compare with the same month a year earlier? Show both amounts. — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H08** Which 5 product categories grew their revenue the most (in BRL) from January-August 2017 to January-August 2018? — Query rejected by safety check: empty query
- **H09** For each customer state with at least 100 delivered orders, what percentage of delivered orders arrived late? — extra columns only
- **H10** Which 5 sellers have the lowest average review score among sellers with at least 30 reviewed orders? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H11** For customers who ordered more than once, what is the average number of days between their first and second order? — Query rejected by safety check: empty query
- **H12** What share of product revenue comes from our top 10% of products by revenue? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H13** For each month of 2018, show the number of orders and the average review score of those orders. — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H16** Show monthly product revenue in 2018 for the seller with the highest total revenue overall. — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H17** How many orders have total payments that differ from their item prices plus freight by more than 1 BRL? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H18** How many distinct customers bought from us in January-August 2017 versus January-August 2018, and what is the percentage change? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H19** What is the average review score for orders delivered on time, 1-7 days late, and more than 7 days late? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H20** In which 5 customer states do the largest share of credit card payments use more than one installment? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H21** For each product category, which product sold the most units? Show the category, product id and units. — wrong result (74 rows vs 73 expected)
- **H22** What percentage of revenue in 2018 came from repeat customers (customers who had already ordered before)? — Query rejected by safety check: empty query
- **H24** What is the average delivery time in days for each seller state, for delivered orders, slowest first? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **H25** What fraction of orders in each month of 2018 received a 1 or 2 star review, in percent? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **M01** What was our product revenue in each year? — wrong result (3 rows vs 3 expected)
- **M04** Which 5 product categories brought in the most revenue last quarter? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **M09** Which customer state has the highest average review score? — extra columns only
- **M13** Which 5 sellers received the most orders? — extra columns only
- **M15** How many units of each product category were sold in August 2018? — Query rejected by safety check: could not parse SQL: Invalid expression / Unexpected token. Line 1, Col: 3.
- **M16** Which payment type brings in the most money? — extra columns only
- **M17** Which month of 2017 had the highest product revenue? — wrong result (1 rows vs 1 expected)
- **M19** How many orders were placed on each day of the week (0 = Sunday through 6 = Saturday)? — extra columns only
- **M26** What is the average review score for orders delivered on time compared with orders delivered late? — wrong result (2 rows vs 2 expected)
- **M27** Which product category has the heaviest products on average? — extra columns only
- **M29** How many orders were placed in each quarter of 2017? — wrong result (4 rows vs 4 expected)
- **M30** Which 10 products sold the most units? — extra columns only
- **M33** Which 5 sellers based in SP state made the most product revenue? — extra columns only
- **M36** What is the busiest hour of the day for placing orders? — extra columns only
